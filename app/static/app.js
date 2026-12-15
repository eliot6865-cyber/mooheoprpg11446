(() => {
  "use strict";

  const waitForLocalEngine = () => {
    if (window.localEngineReady) return window.localEngineReady;
    return new Promise((resolve, reject) => {
      document.addEventListener("local-engine-ready", () => window.localEngineReady.then(resolve, reject), { once: true });
    });
  };

  const gmAiSession = window.__WUXIA_GM_AI_SESSION || (window.__WUXIA_GM_AI_SESSION = {
    history: [],
    transcript: [],
    summary: "",
    pendingTurn: null,
    pendingCommand: null
  });
  if (typeof gmAiSession.summary !== "string") gmAiSession.summary = "";
  function resetGmAiSession() {
    gmAiSession.history.length = 0;
    gmAiSession.transcript.length = 0;
    gmAiSession.summary = "";
    gmAiSession.pendingTurn = null;
    gmAiSession.pendingCommand = null;
  }

  const panels = [
    ["기본 상태", "날짜·시각·연호·황제·계절·날씨·위치·경지·기혈·내력·화폐·상태·목표."],
    ["상세 능력치", "근력·민첩·체력·내구·감각의 수치·경험치·효과를 조회합니다."],
    ["신체 상태", "신체 부위별 부상·심각도·효과·회복 상태를 조회합니다."],
    ["무공", "심법·공격·방어·경공, 숙련도·초식·MP·효과·습득 경위를 조회합니다."],
    ["장비", "장착/휴대 장비, 성능·효과·이력·소유권과 보유 상태를 조회합니다."],
    ["인벤토리", "돈·영약·약재·서적·상품·수량·무게·효과·사용 조건을 조회합니다."],
    ["인물 도감", "확인된 인물 정보만 신뢰도와 함께 조회하며 숨겨진 정보는 표시하지 않습니다."],
    ["무공 도감", "확인된 무공의 종류·등급·초식·장단점·습득/숙련 정보를 조회합니다."],
    ["장비 도감", "장비의 외형·재료·성능·상성·획득 경위·소유권·전승을 조회합니다."],
    ["지역 도감", "방문한 지역의 지리·기후·교통·특산·세력·인물·위험·사건을 조회합니다."],
    ["은원 도감", "은혜·빚·약속·원한·상태·위험·출처를 호감/적대와 분리해 조회합니다."],
    ["전투 기록", "전투 차수·주사위·기혈·내력·행동력·무공·피해·부상·깨달음·목격자를 조회합니다."],
    ["세력 도감", "조직·계층·구성원·전력·자산·경제·영역·정치·목표·관계를 조회합니다."],
    ["퀘스트·임무", "등급·의뢰인·목표·조건·보상·기한·적·기여도·결과를 조회합니다."],
    ["세계 현황", "확인된 날짜·시각·세력 동향·지역 사건·소문·주요 NPC 이동을 조회합니다."],
    ["대화·상호작용", "NPC 신원·관계·감정·상태·대화 이력 및 선택 가능한 상호작용을 표시합니다."],
    ["저장 UI", "저장본·백업·복원·검증 상태와 규칙/검증기 메타데이터를 표시합니다."],
    ["수련·성장", "능력치 XP·무공 수련·심법·수련 효율·깨달음·돌파·수련 기록을 조회합니다."],
    ["상점·거래", "재고·가격·품질·구매·판매·흥정·상인 재고·희귀품 경로를 조회합니다."],
    ["지도·이동", "지도·방문 여부·경로·거리·시간·이동 수단·사건·위험을 조회합니다."],
    ["명성·평판·수배", "강호 명성·별호·지역/세력/개인 평판·악명·범죄·현상금·소문을 조회합니다."],
    ["시간·일정·생활", "12시진·NPC 일정·식사·수면·휴식·목욕·체류·수련·여행·기한을 조회합니다."],
    ["전투 준비·전술", "상대 정보·환경·기혈·내력·부상·장비·무공·거리·계획·정보 신뢰도를 조회합니다."],
    ["제작·연구", "제작·연구의 재료·도구·시설·조건·진행·예상 결과·실패 위험·이력을 조회합니다."],
    ["감정·관찰", "확인/추정/미확인 결과와 정보 신뢰도를 표시합니다. 실제 행동은 별도 규칙을 따릅니다."],
    ["기연·비밀 탐색", "발견한 단서·지도·소문·위험을 조회하며 미발견 비밀과 보상은 숨깁니다."],
    ["서신·연락", "발신자·수신자·발송 시각·수단·도착 시간·상태·내용을 조회합니다."],
    ["종합 기록·통계", "연대기·성장·전투·지역 방문·관계·재정·업적·세계 영향력을 조회합니다."],
    ["도움말·게임 안내", "전체 메뉴와 전투·성장·무공·지도 등 분야별 안내를 표시합니다."]
  ];

  // Bind the menu before the larger panel code runs so unrelated rendering errors
  // cannot leave the primary navigation button inert.
  const menuToggle = document.getElementById("menu-toggle");
  const aiGmShortcut = document.getElementById("ai-gm-shortcut");
  const workspace = document.querySelector(".workspace");
  const gameSidebar = document.getElementById("game-sidebar");
  if (menuToggle && workspace && gameSidebar) {
    const setMenuOpen = (open) => {
      const shouldOpen = Boolean(open);
      gameSidebar.hidden = !shouldOpen;
      workspace.classList.toggle("menu-collapsed", !shouldOpen);
      menuToggle.setAttribute("aria-expanded", String(shouldOpen));
      menuToggle.setAttribute("aria-label", shouldOpen ? "게임 메뉴 닫기" : "게임 메뉴 열기");
      menuToggle.textContent = shouldOpen ? "☰ 메뉴 닫기" : "☰ 메뉴 열기";
      const drawerClose = document.getElementById("menu-drawer-close");
      if (drawerClose) drawerClose.hidden = !shouldOpen;
    };
    const setGameMenuVisible = (visible) => {
      menuToggle.hidden = !visible;
      if (aiGmShortcut) aiGmShortcut.hidden = !visible;
      if (!visible) {
        gameSidebar.hidden = true;
        workspace.classList.add("menu-collapsed");
        menuToggle.setAttribute("aria-expanded", "false");
        menuToggle.setAttribute("aria-label", "게임 메뉴 열기");
        menuToggle.textContent = "☰ 메뉴 열기";
      } else {
        setMenuOpen(true);
      }
    };
    setGameMenuVisible(false);
    document.getElementById("menu-drawer-close")?.addEventListener("click", () => setMenuOpen(false));
    menuToggle.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      setMenuOpen(gameSidebar.hidden);
    }, { capture: true });
    window.setGameMenuVisible = setGameMenuVisible;
  }

  let playerReadModel = null;
  let playerRecoveryStatusText = "";
  let currentPanelIndex = 0;
  const playerDataPanel = document.getElementById("player-data-panel");
  const playerDataTitle = document.getElementById("player-data-title");
  const playerDataDescription = document.getElementById("player-data-description");
  const playerDataContent = document.getElementById("player-data-content");
  const helpPanelControls = document.getElementById("help-panel-controls");
  const helpPanelLinks = document.getElementById("help-panel-links");
  const refreshPlayerViewButton = document.getElementById("refresh-player-view");
  const advanceWorldTimeButton = document.getElementById("advance-world-time");
  const worldTimeActionResult = document.getElementById("world-time-action-result");
  const playerRecoveryControls = document.getElementById("player-recovery-controls");
  const playerTravelControls = document.getElementById("player-travel-controls");
  const playerOpportunityControls = document.getElementById("player-opportunity-controls");
  const playerOpportunityForm = document.getElementById("player-opportunity-form");
  const playerOpportunityResult = document.getElementById("player-opportunity-result");
  const playerTravelForm = document.getElementById("player-travel-form");
  const playerTravelDestination = document.getElementById("player-travel-destination");
  const playerTravelDestinationList = document.getElementById("player-travel-destination-list");
  const playerTravelStop = document.getElementById("player-travel-stop");
  const playerTravelResult = document.getElementById("player-travel-result");
  const playerRecoveryForm = document.getElementById("player-recovery-form");
  const playerRecoveryMethod = document.getElementById("player-recovery-method");
  const playerRecoveryMethodLabel = document.getElementById("player-recovery-method-label");
  const playerRecoveryResult = document.getElementById("player-recovery-result");
  const questCompleteControls = document.getElementById("quest-complete-controls");
  const questAcceptControls = document.getElementById("quest-accept-controls");
  const questAcceptForm = document.getElementById("quest-accept-form");
  const questAcceptResult = document.getElementById("quest-accept-result");
  const questCompleteForm = document.getElementById("quest-complete-form");
  const questCompleteResult = document.getElementById("quest-complete-result");
  const questAbandonForm = document.getElementById("quest-abandon-form");
  const questAbandonResult = document.getElementById("quest-abandon-result");
  const questClaimControls = document.getElementById("quest-claim-controls");
  const questClaimForm = document.getElementById("quest-claim-form");
  const questClaimResult = document.getElementById("quest-claim-result");
  const informationShareControls = document.getElementById("information-share-controls");
  const informationShareForm = document.getElementById("information-share-form");
  const informationShareResult = document.getElementById("information-share-result");
  const currencyGiftControls = document.getElementById("currency-gift-controls");
  const currencyGiftForm = document.getElementById("currency-gift-form");
  const currencyGiftResult = document.getElementById("currency-gift-result");
  const inventoryTransferControls = document.getElementById("inventory-transfer-controls");
  const inventoryTransferForm = document.getElementById("inventory-transfer-form");
  const inventoryTransferItem = document.getElementById("inventory-transfer-item");
  const inventoryTransferResult = document.getElementById("inventory-transfer-result");
  const familyCreateControls = document.getElementById("family-create-controls");
  const familyCreateForm = document.getElementById("family-create-form");
  const familyCreateResult = document.getElementById("family-create-result");
  const injuryControls = document.getElementById("injury-controls");
  const injuryConditionForm = document.getElementById("injury-condition-form");
  const injuryUseItemForm = document.getElementById("injury-use-treatment-item-form");
  const injuryItemTarget = document.getElementById("injury-item-target");
  const injuryItemCondition = document.getElementById("injury-item-condition");
  const injuryItemId = document.getElementById("injury-item-id");
  const injuryBeginTreatmentForm = document.getElementById("injury-begin-treatment-form");
  const injuryTreatmentTarget = document.getElementById("injury-treatment-target");
  const injuryTreatmentCondition = document.getElementById("injury-treatment-condition");
  const injuryBeginTarget = document.getElementById("injury-begin-target");
  const injuryCompleteTreatmentForm = document.getElementById("injury-complete-treatment-form");
  const injuryCompleteTarget = document.getElementById("injury-complete-target");
  const injuryActionResult = document.getElementById("injury-action-result");
  const combatControls = document.getElementById("combat-controls");
  const trainingControls = document.getElementById("training-controls");
  const playerDeathControls = document.getElementById("player-death-controls");
  const playerDeathEndButton = document.getElementById("player-death-end");
  const playerDeathRestoreButton = document.getElementById("player-death-restore");
  const playerDeathResult = document.getElementById("player-death-result");
  let playerGameEnded = false;
  let playerDeathRestoreBusy = false;
  const playerPanelData = {
    0: ["dashboard", "현재 상태와 세계 시각"],
    1: ["character_sheet.growth", "능력치·경험치·통찰"],
    2: ["character_sheet.condition", "확인된 부상과 상태"],
    3: ["character_sheet.martial_arts", "보유 무공과 초식"],
    4: ["inventory", "현재 보유·소유 중인 장비 후보 물품"],
    5: ["inventory", "인벤토리와 물품 보유 상태"],
    6: ["character_codex", "정본 공개 인물 프로필"],
    7: ["character_sheet.martial_arts", "주인공이 실제 보유한 무공과 초식"],
    8: ["inventory", "현재 확인 가능한 장비·물품 및 취득 이력"],
    9: ["travel_destinations", "현재 이동 기록과 정본 경로 목적지"],
    10: ["relationships", "플레이어가 형성한 관계·은원 기록"],
    11: ["combat_history", "플레이어가 참여한 전투 기록"],
    12: ["faction_codex", "정본 공개 세력 목록"],
    13: ["quest_board", "공개 의뢰와 플레이어의 참여 기록"],
    14: ["public_rumors", "세계에 공개된 소문과 정보"],
    15: ["messages", "주인공이 발신하거나 실제 전달받은 서신"],
    16: ["save_records", "이 기기의 로컬 저장본과 검증 상태"],
    17: ["character_sheet", "경지·체질·경맥·단전·능력치·무공 성장 정보"],
    18: ["economy", "개인 화폐 및 거래 기록"],
    19: ["player_travel", "현재 이동·경로·거리·시진·도착 기록"],
    20: ["reputation_history", "주인공과 직접 관련된 실제 명성·평판·범죄·현상금 사건"],
    21: ["player_schedule", "주인공 본인의 일정과 현재 세계 시각"],
    22: ["combat_preparation", "진행 중 전투·내 AP/HP/MP·활성 방어·확인된 상대 정보"],
    23: ["crafting_research_history", "주인공이 직접 수행하거나 목격한 제작·연구 사건"],
    24: ["opportunity_journal", "발견한 기연과 플레이어가 확인한 단서"],
    25: ["opportunity_journal", "발견한 기연 및 단서"],
    26: ["known_information", "플레이어가 확인한 정보와 전달 가능한 정보"],
    27: ["chronicle", "종합 사건 연대기"]
  };
  function populateKnownNpcOptions() {
    const candidates = Array.isArray(playerReadModel?.nearby_known_npcs) ? playerReadModel.nearby_known_npcs : [];
    const selectors = [
      "currency-gift-recipient", "inventory-transfer-recipient", "information-share-recipient",
      "combat-start-target", "combat-attack-target", "combat-start-opponents"
    ];
    for (const id of selectors) {
      const select = document.getElementById(id);
      if (!select) continue;
      const previous = select.multiple ? [...select.selectedOptions].map(option => option.value) : [select.value];
      select.replaceChildren();
      if (!select.multiple) {
        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = candidates.length ? "주변 인물 선택" : "현재 위치에서 선택 가능한 인물 없음";
        select.append(placeholder);
      }
      for (const person of candidates) {
        const value = person.character_id || person.npc_id || person.person_id;
        const name = person.name || person.person_name || person.display_name;
        if (typeof value !== "string" || !value.trim() || typeof name !== "string" || !name.trim()) continue;
        const option = document.createElement("option");
        option.value = value;
        option.textContent = name + (person.alias ? " · " + person.alias : "");
        option.selected = previous.includes(value);
        select.append(option);
      }
      if (!select.multiple && previous[0] && [...select.options].some(option => option.value === previous[0])) select.value = previous[0];
      select.disabled = candidates.length === 0;
    }
  }

  function nearbyNpcName(characterId) {
    const person = (playerReadModel?.nearby_known_npcs || []).find(item =>
      (item.character_id || item.npc_id || item.person_id) === characterId
    );
    return person?.name || person?.person_name || "주변 인물";
  }

  function fillNamedSelect(select, entries, getId, getLabel, placeholder, optional = false) {
    if (!select) return;
    const previous = select.value;
    select.replaceChildren();
    const first = document.createElement("option");
    first.value = "";
    first.textContent = placeholder;
    select.append(first);
    for (const entry of entries) {
      const id = getId(entry);
      if (typeof id !== "string" || !id.trim()) continue;
      const option = document.createElement("option");
      option.value = id;
      option.textContent = getLabel(entry);
      select.append(option);
    }
    const previousExists = [...select.options].some(option => option.value === previous && previous !== "");
    if (previousExists) select.value = previous;
    else if (!optional && entries.length) select.value = getId(entries[0]);
    select.disabled = !entries.length;
    if (optional) {
      first.textContent = "선택 안 함";
      select.disabled = false;
    }
  }

  function getQuestChoices(activeOnly = false) {
    const journal = (playerReadModel?.quest_journal || []).map(row => ({
      quest: row.quest || {},
      participation: row.participation || {}
    }));
    return journal.filter(row => !activeOnly || ["수락", "진행중"].includes(row.participation.status));
  }

  function populateQuestAndOpportunityOptions() {
    const board = playerReadModel?.quest_board || [];
    const active = getQuestChoices(true);
    const completed = getQuestChoices(false).filter(row =>
      row.quest.status === "완료" && row.participation.status === "완료"
    );
    const questLabel = q => [q.objective || q.client || "의뢰", q.grade ? "등급 " + q.grade : ""].filter(Boolean).join(" · ");
    fillNamedSelect(document.getElementById("quest-accept-id"), board,
      q => q.quest_id, questLabel, "공개 의뢰 선택");
    fillNamedSelect(document.getElementById("quest-complete-id"), active,
      row => row.quest.quest_id, row => questLabel(row.quest), "진행 중인 의뢰 선택");
    fillNamedSelect(document.getElementById("quest-abandon-id"), active,
      row => row.quest.quest_id, row => questLabel(row.quest), "진행 중인 의뢰 선택");
    fillNamedSelect(document.getElementById("quest-claim-id"), completed,
      row => row.quest.quest_id, row => questLabel(row.quest), "보상 수령 가능한 완료 의뢰 선택");
    const optionalQuestOptions = [document.getElementById("player-opportunity-quest"), document.getElementById("player-travel-quest")];
    optionalQuestOptions.forEach(select => fillNamedSelect(select, active,
      row => row.quest.quest_id, row => questLabel(row.quest), "연결하지 않음", true));
    const opportunities = playerReadModel?.opportunity_journal || [];
    fillNamedSelect(document.getElementById("player-opportunity-id"), opportunities,
      item => item.opportunity_id,
      item => {
        const info = (item.known_information || []).map(x => x.summary).filter(Boolean)[0];
        return info || ("확인한 기연 · " + (item.knowledge_status || "정보 보유"));
      },
      "확인한 기연 선택");
  }

  function populateCombatOptions() {
    const preparation = playerReadModel?.combat_preparation || {};
    const encounters = preparation.active_encounters || [];
    const encounterLabel = item => (item.location_id ? "현재 장소의 전투" : "진행 중 전투") +
      " · " + (item.round_number || 1) + "회차" +
      (item.current_actor_name ? " · 현재 행동자 " + item.current_actor_name : "");
    const encounterSelect = document.getElementById("combat-active-encounter");
    fillNamedSelect(encounterSelect, encounters, item => item.encounter_id, encounterLabel, "진행 중인 전투 없음");
    const selectedEncounter = encounters.find(item => item.encounter_id === encounterSelect?.value) || encounters[0];
    document.querySelectorAll("#combat-controls input[name='encounter_id']").forEach(input => {
      input.value = selectedEncounter?.encounter_id || "";
    });
    const opponents = selectedEncounter?.opponents || [];
    const targets = [...new Map(opponents.map(person => [person.character_id, person])).values()];
    fillNamedSelect(document.getElementById("combat-attack-target"), targets,
      item => item.character_id, item => item.name + (item.side ? " · " + item.side : ""),
      "전투 상대 선택");
    const arts = playerReadModel?.character_sheet?.martial_arts || [];
    document.querySelectorAll("#combat-controls .combat-martial-art").forEach(select => {
      fillNamedSelect(select, arts, art => art.martial_art_id,
        art => art.name || "보유 무공", "무공 선택", !select.required);
    });
    document.querySelectorAll("#combat-controls .combat-technique").forEach(select => {
      const artField = select.name === "counter_technique_id" ? "counter_martial_art_id" : "martial_art_id";
      const artSelect = select.closest("form")?.querySelector("[name='" + artField + "']");
      const art = arts.find(item => item.martial_art_id === artSelect?.value);
      const techniques = art?.techniques || [];
      fillNamedSelect(select, techniques, item => item.technique_id,
        item => item.name || "초식", "초식 선택", !select.required);
      if (select.required) select.disabled = !techniques.length;
    });
    const statuses = preparation.player?.status_conditions || playerReadModel?.character_sheet?.condition?.status_conditions || [];
    fillNamedSelect(document.querySelector("#combat-status-recovery-form .combat-status-condition"), statuses,
      item => item.condition_id || item.status_condition_id,
      item => item.name || item.label || item.condition || "상태 이상",
      "회복할 상태 선택");
    const destinations = playerReadModel?.direct_travel_destinations || [];
    document.querySelectorAll(".combat-retreat-destination").forEach(select =>
      fillNamedSelect(select, destinations,
        item => item.location_id,
        (item, index) => item.location_name || item.name || item.label || ("이동 가능한 목적지 " + (destinations.indexOf(item) + 1)),
        "후퇴 목적지 선택"));
    const hasEncounter = encounters.length > 0;
    document.querySelectorAll("#combat-controls form").forEach(form => {
      const button = form.querySelector("button[type='submit']");
      if (button) button.disabled = !hasEncounter;
    });
    const startButton = document.querySelector("#combat-start-form button[type='submit']");
    if (startButton) startButton.disabled = !(playerReadModel?.nearby_known_npcs || []).length;
  }

  function populateTrainingOptions() {
    const type = document.querySelector("#training-form [name='training_type']")?.value || "core_stat";
    const target = document.getElementById("training-target");
    const techniqueLabel = document.getElementById("training-technique-label");
    const technique = document.getElementById("training-technique");
    const sheet = playerReadModel?.character_sheet || {};
    const arts = sheet.martial_arts || [];
    let entries = [];
    let id = item => item.value;
    let label = item => item.label;
    if (type === "core_stat") {
      const stats = sheet.growth?.core_stats || playerReadModel?.dashboard?.character?.core_stats || {};
      const names = { STR: "근력", AGI: "민첩", STA: "체력", DUR: "내구", SENSE: "감각" };
      entries = Object.keys(stats).map(key => ({ value: key, label: names[key] || key }));
    } else if (type === "martial_art" || type === "technique") {
      entries = arts.map(art => ({ value: art.martial_art_id, label: art.name || "보유 무공" }));
    } else if (type === "insight") {
      const insights = sheet.growth?.insights || playerReadModel?.dashboard?.character?.insights || {};
      entries = Object.keys(insights).map(key => ({ value: key, label: key }));
    } else {
      entries = [{ value: type, label: type === "meridian" ? "경맥" : "단전" }];
    }
    fillNamedSelect(target, entries, id, label, "수련 대상 선택");
    if (techniqueLabel) techniqueLabel.hidden = type !== "technique";
    if (technique) {
      const selectedArt = arts.find(art => art.martial_art_id === target?.value);
      fillNamedSelect(technique, selectedArt?.techniques || [],
        item => item.technique_id, item => item.name || "초식", "수련할 초식 선택");
      technique.disabled = type !== "technique" || !(selectedArt?.techniques || []).length;
    }
  }

  document.querySelector("#training-form [name='training_type']")?.addEventListener("change", populateTrainingOptions);
  document.getElementById("training-target")?.addEventListener("change", populateTrainingOptions);
  document.querySelectorAll("#combat-controls .combat-martial-art").forEach(select =>
    select.addEventListener("change", () => populateCombatOptions()));
  document.getElementById("combat-active-encounter")?.addEventListener("change", populateCombatOptions);

  function populateInformationShareOptions() {
    const select = document.getElementById("information-share-source");
    const previous = select.value;
    select.replaceChildren();
    for (const info of (playerReadModel?.known_information || [])) {
      const option = document.createElement("option");
      option.value = info.information_id;
      option.textContent = info.summary || info.subject_name || "확인한 정보";
      select.append(option);
    }
    if ([...select.options].some(option => option.value === previous)) select.value = previous;
    if (!select.options.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "전달 가능한 확인 정보가 없습니다.";
      select.append(option);
    }
    select.disabled = !(playerReadModel?.known_information || []).length;
  }

  function populateInventoryTransferOptions() {
    if (!inventoryTransferItem || !playerReadModel) return;
    const previous = inventoryTransferItem.value;
    inventoryTransferItem.replaceChildren();
    const playerId = playerReadModel.character_sheet?.identity?.character_id;
    const locationKey = (value) => {
      if (typeof value === "string") return value;
      if (value && typeof value === "object" && typeof value.location_id === "string") {
        return value.location_id;
      }
      return null;
    };
    const playerLocation = locationKey(playerReadModel.character_sheet?.identity?.location);
    const eligible = (playerReadModel.inventory?.held || []).filter(item =>
      item.owner_id === playerId
      && item.holder_id === playerId
      && playerLocation !== null
      && locationKey(item.current_location) === playerLocation
    );
    for (const item of eligible) {
      const option = document.createElement("option");
      option.value = item.item_id;
      option.textContent = `${item.name} ×${item.quantity}개`;
      inventoryTransferItem.append(option);
    }
    if (!eligible.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "증여 가능한 물품이 없습니다.";
      inventoryTransferItem.append(option);
    }
    if (eligible.some(item => item.item_id === previous)) inventoryTransferItem.value = previous;
    inventoryTransferItem.disabled = eligible.length === 0;
  }

  function populatePlayerTravelDestinationOptions() {
    if (!playerTravelDestination || !playerReadModel) return;
    playerTravelDestinationList?.replaceChildren();
    const destinations = playerReadModel.direct_travel_destinations || [];
    const isTraveling = (playerReadModel.player_travel || []).some(item => item.status === "이동중");
    const previous = playerTravelDestination.value;
    playerTravelDestination.replaceChildren();
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = destinations.length ? "목적지를 선택하세요" : "현재 이동 가능한 목적지 없음";
    playerTravelDestination.append(placeholder);
    for (const destination of destinations) {
      const option = document.createElement("option");
      option.value = destination.location_id;
      option.textContent = destination.location_name || destination.name || destination.label || destination.location_id;
      playerTravelDestination.append(option);
    }
    if ([...playerTravelDestination.options].some(option => option.value === previous)) playerTravelDestination.value = previous;
    playerTravelDestination.disabled = isTraveling || destinations.length === 0;
    const note = document.createElement("p");
    note.textContent = destinations.length ? "목적지는 이름으로 선택합니다. 이동 경로와 소요 시간은 정본 엔진이 판정합니다." : "현재 위치에서 바로 연결된 목적지가 없습니다.";
    playerTravelDestinationList?.append(note);
  }

  let savePanelRequest = 0;

  async function renderSavePanel() {
    const requestId = ++savePanelRequest;
    playerDataDescription.textContent = "이 기기의 브라우저 저장본을 관리합니다. 파일로 내보내거나 다른 기기에서 가져올 수 있습니다. 무결성 확인과 외부 검증은 구분됩니다.";
    playerDataContent.replaceChildren();
    const status = document.createElement("p");
    status.textContent = "현재 저장 상태: 자동 저장 사용 · 외부 검증 상태: 미검증";
    const exportButton = document.createElement("button");
    exportButton.type = "button"; exportButton.className = "preview-submit"; exportButton.textContent = "세이브 파일 내보내기";
    let activeSaveExportUrl = null;
    try {
      const contents = await window.localGameEngine.exportSave();
      activeSaveExportUrl = URL.createObjectURL(new Blob([contents], { type: "application/json" }));
    } catch (error) {
      status.textContent = "세이브 파일 준비 실패: " + error.message;
    }
    exportButton.addEventListener("click", () => {
      if (!activeSaveExportUrl) {
        status.textContent = "세이브 파일을 준비하지 못했습니다. 저장 UI를 다시 열어 주세요.";
        return;
      }
      const anchor = document.createElement("a");
      anchor.href = activeSaveExportUrl;
      anchor.download = "wuxia-rpg-save.json";
      document.body.append(anchor); anchor.click(); anchor.remove();
      status.textContent = "세이브 파일을 내보냈습니다. 파일의 검증 상태는 미검증이며, 체크섬은 손상 여부 확인용입니다.";
    });
    const importInput = document.createElement("input"); importInput.type = "file"; importInput.accept = "application/json,.json"; importInput.hidden = true;
    const importButton = document.createElement("button"); importButton.type = "button"; importButton.className = "preview-submit"; importButton.textContent = "세이브 파일 가져오기";
    importButton.addEventListener("click", () => importInput.click());
    importInput.addEventListener("change", async () => {
      const file = importInput.files && importInput.files[0]; if (!file) return;
      importButton.disabled = true; status.textContent = "세이브 파일의 형식·체크섬·정본 버전을 확인하고 있습니다...";
      try {
        const snapshot = await window.localGameEngine.importSave(await file.text());
        resetGmAiSession();
        playerReadModel = snapshot.player;
        playerGameEnded = false;
        window.setGameMenuVisible?.(true);
        status.textContent = "세이브 파일을 가져와 이 기기에 저장했습니다. 외부 검증 상태는 미검증입니다.";
        renderPlayerPanel(0);
      } catch (error) {
        if (error.archiveKey) {
          status.textContent = "정본 버전이 다른 세이브는 복원하지 않았습니다. 원본은 보관했으며 아래에서 내보낼 수 있습니다.";
          await refreshArchiveOptions();
        } else {
          status.textContent = "가져오기 실패: " + error.message;
        }
      } finally { importButton.disabled = false; importInput.value = ""; }
    });
    const archiveSection = document.createElement("div");
    archiveSection.className = "preview-card";
    const archiveHeading = document.createElement("h4");
    archiveHeading.textContent = "보관된 세이브 원본";
    const archiveDescription = document.createElement("p");
    archiveDescription.textContent = "정본 버전 차이 등으로 복원하지 않은 저장본을 원본 그대로 내보냅니다. 내보낸 파일은 현재 정본에 자동 적용되지 않습니다.";
    const archiveSelect = document.createElement("select");
    archiveSelect.setAttribute("aria-label", "보관된 세이브 원본 선택");
    const archiveExportButton = document.createElement("button");
    archiveExportButton.type = "button";
    archiveExportButton.className = "preview-submit";
    archiveExportButton.textContent = "보관본 원본 내보내기";
    const archiveStatus = document.createElement("p");
    archiveStatus.className = "pending-footnote";
    const archiveDataByKey = new Map();
    async function refreshArchiveOptions() {
      archiveSelect.replaceChildren();
      archiveDataByKey.clear();
      const archives = await window.localGameEngine.saveStore.listArchives();
      if (!archives.length) {
        const option = document.createElement("option");
        option.value = "";
        option.textContent = "보관된 세이브가 없습니다.";
        archiveSelect.append(option);
        archiveSelect.disabled = true;
        archiveExportButton.disabled = true;
        archiveStatus.textContent = "이 기기에 보관된 원본이 없습니다.";
        return;
      }
      archiveSelect.disabled = false;
      for (const archive of archives) {
        const contents = await window.localGameEngine.saveStore.readArchive(archive.key);
        if (typeof contents === "string" && contents) archiveDataByKey.set(archive.key, { contents, archive });
        const option = document.createElement("option");
        option.value = archive.key;
        const archivedAt = archive.archived_at ? new Date(archive.archived_at).toLocaleString("ko-KR") : "날짜 정보 없음";
        option.textContent = archivedAt + " · " + archive.size.toLocaleString("ko-KR") + "자";
        archiveSelect.append(option);
      }
      archiveExportButton.disabled = !archiveDataByKey.has(archiveSelect.value);
      archiveStatus.textContent = archives.length + "개의 원본 보관본이 있습니다. 원본은 수정하지 않습니다.";
    }
    archiveSelect.addEventListener("change", () => {
      archiveExportButton.disabled = !archiveDataByKey.has(archiveSelect.value);
    });
    archiveExportButton.addEventListener("click", () => {
      const selected = archiveDataByKey.get(archiveSelect.value);
      if (!selected) return;
      const stamp = (selected.archive.archived_at || "backup").replace(/[:.]/g, "-");
      const blob = new Blob([selected.contents], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "wuxia-rpg-archived-save-" + stamp + ".json";
      document.body.append(anchor); anchor.click(); anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      archiveStatus.textContent = "보관된 세이브 원본을 그대로 내보냈습니다. 현재 정본과 호환되는지는 별도 검토가 필요합니다.";
    });
    try { await refreshArchiveOptions(); }
    catch (error) { archiveStatus.textContent = "보관 목록을 불러오지 못했습니다: " + error.message; }
    archiveSection.append(archiveHeading, archiveDescription, archiveSelect, archiveExportButton, archiveStatus);
    if (requestId !== savePanelRequest || currentPanelIndex !== 16) return;
    playerDataContent.append(status, exportButton, importButton, importInput, archiveSection);
    applyPanelScene(16);
  }
  function renderHelpPanel() {
    const shortcuts = [
      ["전투 기록", 11],
      ["전투 준비·전술", 22],
      ["상세 능력치", 1],
      ["수련·성장", 17],
      ["무공", 3],
      ["무공 도감", 7],
      ["지역 도감", 9],
      ["지도·이동", 19]
    ];
    helpPanelLinks.replaceChildren();
    for (const [label, targetIndex] of shortcuts) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "preview-submit";
      button.textContent = label;
      button.addEventListener("click", () => {
        const target = getPanelButton(targetIndex);
        if (target) target.click();
      });
      helpPanelLinks.append(button);
    }

    const bridge = document.createElement("section");
    bridge.id = "gm-ai-bridge";
    bridge.className = "preview-card gm-ai-bridge";
    bridge.setAttribute("aria-label", "AI GM 자동 서술");
    const dialogueBackButton = document.createElement("button");
    dialogueBackButton.type = "button";
    dialogueBackButton.className = "npc-dialogue-back";
    dialogueBackButton.textContent = "← 플레이 화면으로 돌아가기";
    dialogueBackButton.addEventListener("click", () => {
      document.body.classList.remove("npc-dialogue-mode");
      const homeButton = document.querySelector('.panel-link[data-panel-index="0"]');
      if (homeButton) homeButton.click();
    });
    const dialogueIntro = document.createElement("div");
    dialogueIntro.className = "npc-dialogue-intro";
    const dialogueKicker = document.createElement("p");
    dialogueKicker.className = "npc-dialogue-kicker";
    dialogueKicker.textContent = "FACE TO FACE · JIANGHU";
    const dialogueTitle = document.createElement("h2");
    dialogueTitle.textContent = "인물과 마주하다";
    const dialogueDescription = document.createElement("p");
    dialogueDescription.textContent = "상대에게 직접 말을 건네고, 행동과 말투를 자유롭게 서술해 대화를 이어갑니다.";
    dialogueIntro.append(dialogueKicker, dialogueTitle, dialogueDescription);
    const heading = document.createElement("h3");
    heading.textContent = "AI GM 자동 서술";
    const commandArea = document.createElement("textarea");
    commandArea.rows = 7;
    commandArea.hidden = true;
    commandArea.setAttribute("aria-label", "AI GM 행동 명령 데이터");
    const executeButton = document.createElement("button");
    executeButton.type = "button";
    executeButton.hidden = true;
    const resultArea = document.createElement("pre");
    resultArea.hidden = true;
    const payloadSchemas = {
      recover: { required: ["activity", "elapsed_shijin"], positiveIntegers: ["elapsed_shijin"] },
      accept_quest: { required: ["quest_id"] },
      abandon_quest: { required: ["quest_id"] },
      complete_quest: { required: ["quest_id"] },
      claim_quest_item_reward: { required: ["quest_id"] },
      train: { required: ["training_type", "target_id", "elapsed_shijin"], optional: ["technique_id"], positiveIntegers: ["elapsed_shijin"] },
      travel_start: { required: ["destination_location_id"], optional: ["quest_id"] },
      travel_stop: { required: [] },
      opportunity_discover: { required: ["opportunity_id"], optional: ["quest_id"] },
      opportunity_acquire: { required: ["opportunity_id"], optional: ["quest_id"] },
      injury_record_condition: { required: ["injury_id", "condition"] },
      injury_use_item: { required: ["injury_id", "condition", "item_id"] },
      injury_begin_treatment: { required: ["injury_id"] },
      injury_complete_treatment: { required: ["injury_id"] },
      share_information: { required: ["recipient_id", "source_information_id"] },
      gift_currency: { required: ["recipient_id", "amount_wen"], positiveIntegers: ["amount_wen"] },
      transfer_item: { required: ["recipient_id", "item_id"] },
      create_family: { required: ["name"] },
      combat_start: { required: ["target_id"], optional: ["opponent_ids", "quest_id"], stringArrays: ["opponent_ids"] },
      combat_attack: { required: ["encounter_id", "target_id", "martial_art_id", "technique_id"], optional: ["quest_id"] },
      combat_activate_defense: { required: ["encounter_id", "martial_art_id", "technique_id"] },
      combat_activate_passive_defense: { required: ["encounter_id", "martial_art_id", "technique_id"] },
      combat_npc_turn: { required: ["encounter_id"] },
      combat_retreat: { required: ["encounter_id", "destination_location_id"] },
      combat_respond: { required: ["encounter_id", "response"], optional: ["martial_art_id", "technique_id", "counter_martial_art_id", "counter_technique_id"] },
      combat_recover_status: { required: ["encounter_id", "condition_id"] },
      advance_time: { required: [], optional: ["shijin"], positiveIntegers: ["shijin"] }
    };
    function validatePayload(action, payload) {
      const schema = payloadSchemas[action];
      if (!schema) throw new Error("기존 엔진에서 허용하지 않는 행동입니다: " + String(action));
      const required = schema.required || [];
      const optional = schema.optional || [];
      const allowed = new Set([...required, ...optional]);
      const unknown = Object.keys(payload).filter(key => !allowed.has(key));
      if (unknown.length) throw new Error("행동 payload에 허용되지 않은 필드가 있습니다: " + unknown.join(", "));
      for (const key of required) {
        if (!Object.prototype.hasOwnProperty.call(payload, key)) throw new Error("필수 행동 정보가 없습니다: " + key);
      }
      const nonStringKeys = new Set([...(schema.positiveIntegers || []), ...(schema.stringArrays || [])]);
      for (const key of [...required, ...optional]) {
        if (!Object.prototype.hasOwnProperty.call(payload, key) || nonStringKeys.has(key)) continue;
        if (typeof payload[key] !== "string" || !payload[key].trim()) {
          throw new Error(key + " 값은 비어 있지 않은 문자열이어야 합니다.");
        }
      }
      for (const key of schema.positiveIntegers || []) {
        if (Object.prototype.hasOwnProperty.call(payload, key)
            && (!Number.isSafeInteger(payload[key]) || payload[key] < 1)) {
          throw new Error(key + " 값은 1 이상의 정수여야 합니다.");
        }
      }
      for (const key of schema.stringArrays || []) {
        if (Object.prototype.hasOwnProperty.call(payload, key)
            && (!Array.isArray(payload[key]) || payload[key].some(value => typeof value !== "string" || !value.trim()))) {
          throw new Error(key + " 값은 비어 있지 않은 문자열 배열이어야 합니다.");
        }
      }
    }
    const aiPanel = document.createElement("section");
    aiPanel.className = "preview-card gm-ai-chat";
    aiPanel.setAttribute("aria-label", "자유 서술 및 NPC 대화 AI GM");
    const aiHeading = document.createElement("h4");
    aiHeading.textContent = "자유 서술 · NPC 대화";
    const npcTargetHint = document.createElement("p");
    npcTargetHint.className = "gm-ai-npc-target-hint";
    npcTargetHint.textContent = "NPC·아이템·무공·목적지는 이름과 의도만 자연스럽게 서술하세요. 내부 식별자는 현재 공개된 게임 기록에서 자동으로 연결합니다.";
    const aiTranscript = document.createElement("div");
    aiTranscript.className = "preview-result";
    aiTranscript.setAttribute("role", "log");
    aiTranscript.setAttribute("aria-live", "polite");
    aiTranscript.textContent = gmAiSession.transcript.length ? "" : "AI GM 대화 기록이 여기에 표시됩니다.";
    const aiSuggestions = document.createElement("div");
    aiSuggestions.className = "gm-ai-suggestions";
    aiSuggestions.setAttribute("aria-label", "GM이 제안하는 다음 행동 · 선택 사항");
    aiSuggestions.hidden = true;
    const aiInput = document.createElement("textarea");
    aiInput.rows = 3;
    aiInput.maxLength = 3000;
    aiInput.placeholder = "예: 객잔에 들어가 구석 자리에 앉아 주변 사람들의 대화를 듣는다.";
    aiInput.setAttribute("aria-label", "자유 서술 또는 NPC에게 할 말");
    const aiControls = document.createElement("div");
    aiControls.className = "preview-actions";
    const aiSendButton = document.createElement("button");
    aiSendButton.type = "button";
    aiSendButton.className = "preview-submit";
    aiSendButton.textContent = "AI GM에게 말하기";
    const aiExecuteButton = document.createElement("button");
    aiExecuteButton.type = "button";
    aiExecuteButton.className = "preview-submit";
    aiExecuteButton.textContent = "제안 행동을 엔진에서 검증·실행";
    aiExecuteButton.hidden = true;
    const aiCancelButton = document.createElement("button");
    aiCancelButton.type = "button";
    aiCancelButton.className = "preview-submit";
    aiCancelButton.textContent = "행동 제안 취소";
    aiCancelButton.hidden = true;
    const aiStatus = document.createElement("p");
    aiStatus.className = "pending-footnote gm-ai-status";
    aiStatus.setAttribute("role", "status");
    let pendingAiTurn = gmAiSession.pendingTurn;
    const aiConfigured = Boolean(window.WuxiaGmAI && window.WuxiaGmAI.isConfigured());
    const aiRemoteConfigured = Boolean(window.WuxiaGmAI && window.WuxiaGmAI.remoteConfigured());
    aiStatus.textContent = aiRemoteConfigured
      ? "Cloudflare 무료 AI를 우선 사용하며, 한도 초과 시 기기 내 AI로 자동 전환합니다."
      : aiConfigured
        ? "기기 내 AI를 사용할 수 있습니다. 첫 실행 시 모델을 다운로드한 뒤 이 기기에 캐시합니다."
        : "이 브라우저에서 AI 서술을 사용할 수 없습니다. WebGPU 지원 브라우저가 필요합니다.";
    if (window.WuxiaGmAI && typeof window.WuxiaGmAI.onLocalProgress === "function") {
      window.WuxiaGmAI.onLocalProgress(function (message) {
        if (message) aiStatus.textContent = message;
      });
    }
    aiInput.disabled = !aiConfigured;
    aiSendButton.disabled = !aiConfigured;
    if (pendingAiTurn && gmAiSession.pendingCommand) {
      commandArea.value = JSON.stringify(gmAiSession.pendingCommand, null, 2);
      aiExecuteButton.hidden = false;
      aiCancelButton.hidden = false;
      aiStatus.textContent = "이전에 제안된 행동이 실행 대기 중입니다.";
    }
    aiControls.append(aiSendButton, aiExecuteButton, aiCancelButton);
    aiPanel.append(aiHeading, npcTargetHint, aiTranscript, aiSuggestions, aiInput, aiControls, aiStatus);

    const aiHistory = gmAiSession.history;
    function renderAiLine(speaker, content) {
      const line = document.createElement("p");
      const label = document.createElement("strong");
      label.textContent = speaker + "：";
      line.append(label, document.createTextNode(" " + String(content || "")));
      aiTranscript.append(line);
      while (aiTranscript.childElementCount > 24) aiTranscript.firstElementChild.remove();
      aiTranscript.scrollTop = aiTranscript.scrollHeight;
    }
    for (const item of gmAiSession.transcript) renderAiLine(item.speaker, item.content);
    function appendAiLine(speaker, content) {
      const item = { speaker, content: String(content || "") };
      gmAiSession.transcript.push(item);
      while (gmAiSession.transcript.length > 24) gmAiSession.transcript.shift();
      renderAiLine(item.speaker, item.content);
    }
    function renderAiSuggestions(suggestions) {
      aiSuggestions.replaceChildren();
      const options = Array.isArray(suggestions)
        ? suggestions.filter(value => typeof value === "string" && value.trim()).slice(0, 3)
        : [];
      aiSuggestions.hidden = options.length === 0;
      for (const suggestion of options) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "gm-ai-suggestion";
        button.textContent = suggestion.trim().slice(0, 80);
        button.addEventListener("click", () => {
          if (pendingAiTurn) return;
          aiInput.value = button.textContent;
          aiInput.focus();
        });
        aiSuggestions.append(button);
      }
    }
    function pushAiHistory(role, content) {
      aiHistory.push({ role, content: String(content || "").slice(0, 700) });
      while (aiHistory.length > 4) aiHistory.shift();
    }
    function buildAiPublicState(view) {
      // Keep the public scene compact before it reaches either the cloud or
      // device model. Large codex/history records must never block a turn.
      function compactPublicValue(value, depth = 0) {
        if (value == null || typeof value === "boolean" || typeof value === "number") return value;
        if (typeof value === "string") return value.length > 96 ? value.slice(0, 93) + "..." : value;
        if (depth >= 2) return typeof value === "object" ? undefined : value;
        if (Array.isArray(value)) {
          return value.slice(-3).map(item => compactPublicValue(item, depth + 1)).filter(item => item !== undefined);
        }
        if (typeof value === "object") {
          const result = {};
          Object.keys(value).slice(0, 7).forEach(key => {
            const item = compactPublicValue(value[key], depth + 1);
            if (item !== undefined) result[key] = item;
          });
          return result;
        }
        return undefined;
      }
      const compact = {
        dashboard: compactPublicValue(view.dashboard),
        character_sheet: compactPublicValue(view.character_sheet),
        nearby_known_npcs: compactPublicValue((view.nearby_known_npcs || []).slice(0, 8)),
        inventory: {
          held: compactPublicValue((view.inventory?.held || []).slice(0, 8)),
          owned_elsewhere: compactPublicValue((view.inventory?.owned_elsewhere || []).slice(0, 4))
        },
        travel_destinations: compactPublicValue((view.travel_destinations || []).slice(0, 12)),
        direct_travel_destinations: compactPublicValue((view.direct_travel_destinations || []).slice(0, 8)),
        martial_arts: compactPublicValue((view.character_sheet?.martial_arts || []).slice(0, 8)),
        injuries: compactPublicValue((view.character_sheet?.condition?.injuries || []).slice(0, 8)),
        status_conditions: compactPublicValue((view.character_sheet?.condition?.status_conditions || []).slice(0, 8)),
        relationships: compactPublicValue((view.relationships || []).slice(0, 4)),
        quest_journal: compactPublicValue((view.quest_journal || []).slice(-5)),
        quest_board: compactPublicValue((view.quest_board || []).slice(0, 5)),
        known_information: compactPublicValue((view.known_information || []).slice(-6)),
        public_rumors: compactPublicValue((view.public_rumors || []).slice(-3)),
        opportunity_journal: compactPublicValue((view.opportunity_journal || []).slice(0, 4)),
        faction_codex: compactPublicValue((view.faction_codex || []).slice(0, 2)),
        player_schedule: compactPublicValue(view.player_schedule),
        player_travel: compactPublicValue((view.player_travel || []).slice(-1)),
        combat_preparation: compactPublicValue(view.combat_preparation)
      };
      const trimOrder = [
        ["public_rumors", 1], ["known_information", 2], ["relationships", 2],
        ["quest_journal", 2], ["quest_board", 2], ["faction_codex", 1],
        ["opportunity_journal", 1], ["travel_destinations", 4],
        ["direct_travel_destinations", 3], ["martial_arts", 3],
        ["injuries", 3], ["status_conditions", 3], ["inventory", 3],
        ["nearby_known_npcs", 3]
      ];
      const size = () => JSON.stringify(compact).length;
      for (const [key, keep] of trimOrder) {
        if (size() <= 8_000) break;
        if (Array.isArray(compact[key])) compact[key] = compact[key].slice(-keep);
      }
      if (size() > 8_000) {
        delete compact.opportunity_journal;
        delete compact.faction_codex;
        delete compact.player_schedule;
        delete compact.player_travel;
        delete compact.combat_preparation;
        delete compact.travel_destinations;
        delete compact.direct_travel_destinations;
        delete compact.status_conditions;
      }
      // A final fallback preserves the current status and character essentials.
      if (size() > 8_000) {
        return {
          dashboard: compactPublicValue(view.dashboard),
          character_sheet: compactPublicValue(view.character_sheet)
        };
      }
      return compact;
    }
    function buildAiCommandContract() {
      return {
        format: "wuxia-rpg-gm-command",
        format_version: 1,
        required_fields: ["format", "format_version", "rule_version", "world_version", "rules_hash", "expected_world_tick", "action", "payload"],
        action_payload_schemas: Object.fromEntries(Object.entries(payloadSchemas).map(([action, schema]) => [action, {
          required: schema.required,
          optional: schema.optional || [],
          positive_integers: schema.positiveIntegers || [],
          string_arrays: schema.stringArrays || []
        }]))
      };
    }
    function buildAiEngineMetadata(view) {
      const metadata = window.localGameEngine.metadata || {};
      return {
        rule_version: metadata.rule_version,
        world_version: metadata.world_version,
        rules_hash: metadata.rules_hash,
        expected_world_tick: view.dashboard.world_clock.tick
      };
    }
    function resolveActionReferences(command, view) {
      const payload = command?.payload;
      if (!payload || typeof payload !== "object") return command;
      const rows = value => Array.isArray(value) ? value : [];
      const makeEntries = (items, idKey, nameKeys) => rows(items).map(item => {
        const id = item && item[idKey];
        if (typeof id !== "string" || !id.trim()) return null;
        return { id, names: nameKeys.map(key => item[key]).filter(value => typeof value === "string" && value.trim()) };
      }).filter(Boolean);
      const activeEncounters = rows(view.combat_preparation?.active_encounters);
      const npcs = [
        ...makeEntries(view.nearby_known_npcs, "character_id", ["name", "alias", "display_name"]),
        ...makeEntries(activeEncounters.flatMap(encounter => encounter.opponents || []), "character_id", ["name"])
      ];
      const items = makeEntries(view.inventory?.held, "item_id", ["name", "display_name"]);
      const locations = makeEntries(view.travel_destinations, "location_id", ["location_name", "name", "label", "location_id"]);
      const quests = [
        ...makeEntries(view.quest_board, "quest_id", ["objective", "client", "name", "title"]),
        ...makeEntries((view.quest_journal || []).map(item => item.quest || {}), "quest_id", ["objective", "client", "name", "title"])
      ];
      const information = makeEntries(view.known_information, "information_id", ["summary", "title", "name"]);
      const martialArts = makeEntries(view.character_sheet?.martial_arts, "martial_art_id", ["name", "title"]);
      const techniques = rows(view.character_sheet?.martial_arts).flatMap(art => makeEntries(art.techniques, "technique_id", ["name", "title"]));
      const injuries = makeEntries(view.character_sheet?.condition?.injuries, "injury_id", ["name", "body_part"]);
      const encounters = makeEntries(activeEncounters, "encounter_id", ["current_actor_name", "location_id"]);
      const conditions = makeEntries(view.character_sheet?.condition?.status_conditions, "condition_id", ["name", "title"]);
      const normalize = value => String(value || "").normalize("NFKC").toLocaleLowerCase("ko-KR").replace(/[\\s·ㆍ・,，]/g, "").replace(/(에게|한테|으로|에서|을|를|이|가|은|는)$/u, "");
      const resolve = (value, entries, label) => {
        if (typeof value !== "string" || !value.trim() || entries.some(entry => entry.id === value)) return value;
        const key = normalize(value);
        const matches = [...new Map(entries.filter(entry => entry.names.some(name => normalize(name) === key)).map(entry => [entry.id, entry])).values()];
        if (matches.length > 1) throw new Error("‘" + value + "’에 해당하는 " + label + "이(가) 여러 개입니다. 이름이나 특징을 더 구체적으로 말씀해 주세요.");
        return matches.length === 1 ? matches[0].id : value;
      };
      const referenceFields = {
        combat_start: { target_id: [npcs, "상대 인물"], opponent_ids: [npcs, "상대 인물"] },
        combat_attack: { target_id: [npcs, "상대 인물"], encounter_id: [encounters, "전투"], martial_art_id: [martialArts, "무공"], technique_id: [techniques, "초식"] },
        combat_activate_defense: { encounter_id: [encounters, "전투"], martial_art_id: [martialArts, "무공"], technique_id: [techniques, "초식"] },
        combat_activate_passive_defense: { encounter_id: [encounters, "전투"], martial_art_id: [martialArts, "무공"], technique_id: [techniques, "초식"] },
        combat_npc_turn: { encounter_id: [encounters, "전투"] },
        combat_retreat: { encounter_id: [encounters, "전투"], destination_location_id: [locations, "목적지"] },
        combat_respond: { encounter_id: [encounters, "전투"], martial_art_id: [martialArts, "무공"], technique_id: [techniques, "초식"], counter_martial_art_id: [martialArts, "무공"], counter_technique_id: [techniques, "초식"] },
        combat_recover_status: { encounter_id: [encounters, "전투"], condition_id: [conditions, "상태"] },
        injury_record_condition: { injury_id: [injuries, "부상"] },
        injury_use_item: { injury_id: [injuries, "부상"], item_id: [items, "물품"] },
        injury_begin_treatment: { injury_id: [injuries, "부상"] },
        injury_complete_treatment: { injury_id: [injuries, "부상"] },
        share_information: { recipient_id: [npcs, "인물"], source_information_id: [information, "정보"] },
        gift_currency: { recipient_id: [npcs, "인물"] },
        transfer_item: { recipient_id: [npcs, "인물"], item_id: [items, "물품"] },
        travel_start: { destination_location_id: [locations, "목적지"] },
        accept_quest: { quest_id: [quests, "의뢰"] },
        abandon_quest: { quest_id: [quests, "의뢰"] },
        complete_quest: { quest_id: [quests, "의뢰"] },
        claim_quest_item_reward: { quest_id: [quests, "의뢰"] }
      };
      for (const [field, [entries, label]] of Object.entries(referenceFields[command.action] || {})) {
        if (Array.isArray(payload[field])) payload[field] = payload[field].map(value => resolve(value, entries, label));
        else if (Object.prototype.hasOwnProperty.call(payload, field)) payload[field] = resolve(payload[field], entries, label);
      }
      return command;
    }
    aiSendButton.addEventListener("click", async () => {
      const playerInput = aiInput.value.trim();
      if (!playerInput || pendingAiTurn) return;
      aiSendButton.disabled = true;
      aiStatus.textContent = "플레이어 공개 상태를 확인하고 AI GM에게 전달하고 있습니다...";
      const priorAiHistory = aiHistory.slice(-4).map(function (item) { return { role: item.role, content: String(item.content || "").slice(0, 700) }; });
      appendAiLine("나", playerInput);
      pushAiHistory("user", playerInput);
      aiInput.value = "";
      renderAiSuggestions([]);
      try {
        playerReadModel = await window.localGameEngine.readPlayerView();
        const response = await window.WuxiaGmAI.turn({
          mode: "turn",
          player_input: playerInput,
          continuity_summary: gmAiSession.summary,
          conversation_history: priorAiHistory,
          player_visible_state: buildAiPublicState(playerReadModel),
          engine_metadata: buildAiEngineMetadata(playerReadModel),
          command_contract: buildAiCommandContract()
        });
        if (typeof response.continuity_summary === "string" && response.continuity_summary.trim()) gmAiSession.summary = response.continuity_summary.slice(0, 800);
        appendAiLine(response.provider === "device" ? "AI GM · 기기 내" : "AI GM", response.narration);
        pushAiHistory("assistant", response.narration);
        renderAiSuggestions(response.kind === "action" ? [] : response.suggestions);
        if (response.kind === "action") {
          const command = {
            format: "wuxia-rpg-gm-command",
            format_version: 1,
            rule_version: window.localGameEngine.metadata.rule_version,
            world_version: window.localGameEngine.metadata.world_version,
            rules_hash: window.localGameEngine.metadata.rules_hash,
            expected_world_tick: playerReadModel.dashboard.world_clock.tick,
            action: response.command.action,
            payload: response.command.payload,
            gm_narration: response.command.gm_narration || response.narration
          };
          resolveActionReferences(command, playerReadModel);
          validatePayload(command.action, command.payload);
          commandArea.value = JSON.stringify(command, null, 2);
          pendingAiTurn = { playerInput };
          gmAiSession.pendingTurn = pendingAiTurn;
          gmAiSession.pendingCommand = command;
          aiExecuteButton.hidden = false;
          aiCancelButton.hidden = false;
          aiStatus.textContent = "AI가 기존 엔진 행동 하나를 제안했습니다. 실행하거나 취소할 수 있습니다.";
        } else {
          aiExecuteButton.hidden = true;
          aiCancelButton.hidden = true;
          aiStatus.textContent = response.kind === "unsupported"
            ? "현재 엔진에서 실행할 수 없는 요청입니다. 게임 상태는 변경되지 않았습니다."
            : "대화 응답입니다. 게임 시간이나 상태는 변경되지 않았습니다.";
        }
      } catch (error) {
        aiStatus.textContent = "AI GM 요청 실패: " + error.message;
        appendAiLine("안내", error.message);
      } finally {
        aiSendButton.disabled = !aiConfigured || Boolean(pendingAiTurn);
      }
    });
    // The device model is the default when no cloud endpoint is configured.
    // Starting a play session may download the model once; subsequent sessions reuse its browser cache.
    if (!aiRemoteConfigured && aiConfigured) {
      aiStatus.textContent = "기기 내 AI GM이 기본으로 작동합니다. 첫 장면 서술을 위해 모델을 준비하며, 최초 실행 시 다운로드 후 이 기기에 캐시합니다.";
    } else if (!aiConfigured) {
      aiStatus.textContent = "이 브라우저에서는 AI GM을 사용할 수 없습니다. 기기 내 AI에는 WebGPU 지원이 필요합니다.";
    }
    if (currentPanelIndex === 0 && aiConfigured
        && !gmAiSession.openingNarrationRequested && gmAiSession.transcript.length === 0) {
      gmAiSession.openingNarrationRequested = true;
      aiSendButton.disabled = true;
      aiStatus.textContent = aiRemoteConfigured
        ? "현재 위치와 알려진 상황을 확인해 GM이 장면을 서술하고 있습니다..."
        : "기기 내 AI 모델을 준비하고 현재 장면을 서술하고 있습니다. 최초 실행은 다운로드 시간과 기기 성능에 따라 오래 걸릴 수 있습니다.";
      void (async function () {
        try {
          playerReadModel = await window.localGameEngine.readPlayerView();
          const opening = await window.WuxiaGmAI.turn({
            mode: "turn",
            player_input: "새 장면의 첫 GM 서술을 시작하세요. player_visible_state에 근거해 현재 시각, 장소, 실제로 확인된 주변 상황을 몰입감 있는 한국어 문장으로 묘사하세요. 플레이어가 아직 알지 못하는 의뢰·소문·비밀은 언급하지 마세요. 게임 상태를 변경하는 행동 명령은 제안하지 말고 kind는 conversation으로 응답하세요. 끝에는 플레이어가 자유롭게 행동을 서술할 수 있도록 자연스럽게 여지를 남기세요.",
            continuity_summary: "",
            conversation_history: [],
            player_visible_state: buildAiPublicState(playerReadModel),
            engine_metadata: buildAiEngineMetadata(playerReadModel),
            command_contract: buildAiCommandContract()
          });
          if (typeof opening.continuity_summary === "string" && opening.continuity_summary.trim()) {
            gmAiSession.summary = opening.continuity_summary.slice(0, 800);
          }
          if (typeof opening.narration !== "string" || !opening.narration.trim()) {
            throw new Error("AI GM이 첫 장면 서술을 반환하지 않았습니다.");
          }
          appendAiLine(opening.provider === "device" ? "AI GM · 기기 내" : "AI GM", opening.narration);
          pushAiHistory("assistant", opening.narration);
          aiStatus.textContent = "현재 장면 서술을 마쳤습니다. 자유롭게 행동을 입력하세요.";
        } catch (error) {
          aiStatus.textContent = "첫 장면 서술 실패: " + error.message;
          appendAiLine("안내", "장면 서술을 불러오지 못했습니다. AI GM 연결 상태를 확인한 뒤 직접 요청할 수 있습니다.");
        } finally {
          aiSendButton.disabled = !aiConfigured || Boolean(pendingAiTurn);
        }
      })();
    }
    aiInput.addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        aiSendButton.click();
      }
    });
    aiExecuteButton.addEventListener("click", () => {
      if (!pendingAiTurn) return;
      aiExecuteButton.disabled = true;
      aiCancelButton.disabled = true;
      aiStatus.textContent = "로컬 게임 엔진이 행동을 검증하고 실행합니다...";
      executeButton.click();
    });
    aiCancelButton.addEventListener("click", () => {
      pendingAiTurn = null;
      gmAiSession.pendingTurn = null;
      gmAiSession.pendingCommand = null;
      commandArea.value = "";
      appendAiLine("안내", "플레이어가 행동 제안을 취소했습니다. 게임 상태는 변경되지 않았습니다.");
      pushAiHistory("assistant", "플레이어가 제안된 행동을 취소했다. 엔진 상태는 변경되지 않았다.");
      aiExecuteButton.hidden = true;
      aiCancelButton.hidden = true;
      aiSendButton.disabled = !aiConfigured;
      aiStatus.textContent = "행동 제안을 취소했습니다. 게임 상태는 변경되지 않았습니다.";
    });

    executeButton.addEventListener("click", async () => {
      executeButton.disabled = true;
      try {
        const command = JSON.parse(commandArea.value);
        const metadata = window.localGameEngine.metadata || {};
        if (!playerReadModel) playerReadModel = await window.localGameEngine.readPlayerView();
        const currentTick = playerReadModel.dashboard.world_clock.tick;
        if (command.format !== "wuxia-rpg-gm-command" || command.format_version !== 1) {
          throw new Error("지원하지 않는 GM 명령 형식입니다.");
        }
        if (command.rule_version !== metadata.rule_version || command.world_version !== metadata.world_version
            || command.rules_hash !== metadata.rules_hash) {
          throw new Error("정본 또는 세계 버전이 현재 게임과 다릅니다. 새 컨텍스트를 생성하세요.");
        }
        if (!Number.isInteger(command.expected_world_tick) || command.expected_world_tick !== currentTick) {
          throw new Error("오래된 GM 명령입니다. 최신 컨텍스트를 생성해 다시 요청하세요.");
        }
        if (!command.payload || typeof command.payload !== "object" || Array.isArray(command.payload)) {
          throw new Error("행동 payload는 JSON 객체여야 합니다.");
        }
        validatePayload(command.action, command.payload);
        resultArea.textContent = "로컬 엔진이 행동 조건과 대상을 검증하고 판정 중입니다...";
        const actionResult = await window.localGameEngine.runAction(command.action, {
          ...command.payload,
          expected_world_tick: currentTick
        });
        playerReadModel = await window.localGameEngine.readPlayerView();
        const handback = {
          format: "wuxia-rpg-gm-result",
          format_version: 1,
          action: command.action,
          gm_narration_before_resolution: typeof command.gm_narration === "string" ? command.gm_narration : "",
          engine_result: {
            action: command.action,
            execution_status: "executed",
            world_tick_before: currentTick,
            world_tick_after: playerReadModel.dashboard.world_clock.tick
          },
          player_visible_state_after_action: playerReadModel
        };
        resultArea.textContent = "엔진 적용 완료. 공개 상태만 포함한 결과를 준비했습니다.";
        commandArea.value = JSON.stringify(handback, null, 2);
        if (pendingAiTurn && window.WuxiaGmAI && window.WuxiaGmAI.isConfigured()) {
          const pending = pendingAiTurn;
          pendingAiTurn = null;
          gmAiSession.pendingTurn = null;
          gmAiSession.pendingCommand = null;
          try {
            const resolution = await window.WuxiaGmAI.turn({
              mode: "resolution",
              player_input: "앞서 선언한 행동의 실제 엔진 판정 결과를 서술하세요.",
              continuity_summary: gmAiSession.summary,
              conversation_history: aiHistory.slice(-4),
              player_visible_state: buildAiPublicState(playerReadModel),
              engine_metadata: buildAiEngineMetadata(playerReadModel),
              command_contract: buildAiCommandContract(),
              engine_result: handback.engine_result
            });
            if (typeof resolution.continuity_summary === "string" && resolution.continuity_summary.trim()) gmAiSession.summary = resolution.continuity_summary.slice(0, 800);
            appendAiLine(resolution.provider === "device" ? "AI GM · 기기 내" : "AI GM", resolution.narration);
            pushAiHistory("assistant", resolution.narration);
            renderAiSuggestions(resolution.suggestions);
            aiStatus.textContent = "엔진 판정 결과를 확인해 상황을 이어서 서술했습니다.";
          } catch (error) {
            appendAiLine("안내", "엔진 판정과 저장은 완료되었지만 AI 결과 서술에 실패했습니다: " + error.message);
            aiStatus.textContent = "엔진 판정은 완료되었습니다. AI 결과 서술 연결만 실패했습니다.";
          }
          aiExecuteButton.hidden = true;
          aiCancelButton.hidden = true;
          aiExecuteButton.disabled = false;
          aiCancelButton.disabled = false;
          aiSendButton.disabled = !aiConfigured;
        } else {
          resultArea.textContent = "엔진 적용 완료. 공개 상태가 갱신되었습니다.";
        }
      } catch (error) {
        resultArea.textContent = "GM 명령 거부/실패: " + error.message + "\n게임 상태는 엔진의 검증을 통과한 경우에만 변경됩니다.";
        if (pendingAiTurn) {
          pendingAiTurn = null;
          gmAiSession.pendingTurn = null;
          gmAiSession.pendingCommand = null;
          aiExecuteButton.hidden = true;
          aiCancelButton.hidden = true;
          aiExecuteButton.disabled = false;
          aiCancelButton.disabled = false;
          aiSendButton.disabled = !aiConfigured;
          aiStatus.textContent = "엔진이 제안 행동을 거부했습니다. 게임 상태는 변경되지 않았습니다.";
          appendAiLine("안내", "엔진이 제안 행동을 거부했습니다. 게임 상태는 변경되지 않았습니다.");
          pushAiHistory("assistant", "엔진이 제안 행동을 거부했다. 해당 행동은 실행되지 않았고 게임 상태는 변경되지 않았다.");
        }
      } finally {
        executeButton.disabled = false;
      }
    });
    bridge.append(dialogueBackButton, dialogueIntro, heading, aiPanel, commandArea, executeButton, resultArea);
    helpPanelLinks.append(bridge);
  }

  function populateInjuryTreatmentOptions() {
    if (!injuryTreatmentTarget || !injuryTreatmentCondition || !injuryBeginTarget || !injuryCompleteTarget) return;
    const injuries = playerReadModel?.character_sheet?.condition?.injuries || [];
    const active = injuries.filter((injury) => injury && injury.injury_id && injury.status === "진행중");
    const treating = injuries.filter((injury) => injury && injury.injury_id && injury.status === "치료중");
    const previousTarget = injuryTreatmentTarget.value;
    const previousBegin = injuryBeginTarget.value;
    const previousComplete = injuryCompleteTarget.value;
    const makeOption = (value, label) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      return option;
    };
    injuryItemTarget.replaceChildren(makeOption("", "진행 중인 부상 선택"));
    injuryItemCondition.replaceChildren(makeOption("", "부상을 먼저 선택하세요"));
    injuryItemId.replaceChildren(makeOption("", "조건을 먼저 선택하세요"));
    injuryItemTarget.disabled = false;
    injuryItemCondition.disabled = true;
    injuryItemId.disabled = true;
    injuryTreatmentTarget.replaceChildren(makeOption("", "진행 중인 부상 선택"));
    injuryBeginTarget.replaceChildren(makeOption("", "진행 중인 부상 선택"));
    injuryCompleteTarget.replaceChildren(makeOption("", "치료 중인 부상 선택"));
    treating.forEach((injury) => {
      const label = `${injury.name || "부상 기록"} · ${injury.severity || "심각도 미상"}`;
      injuryCompleteTarget.append(makeOption(injury.injury_id, label));
    });
    active.forEach((injury) => {
      const label = `${injury.name || "부상 기록"} · ${injury.severity || "심각도 미상"}`;
      injuryTreatmentTarget.append(makeOption(injury.injury_id, label));
      injuryItemTarget.append(makeOption(injury.injury_id, label));
      const satisfied = new Set(injury.satisfied_treatment_conditions || []);
      const prerequisites = injury.treatment_conditions || [];
      const allSatisfied = prerequisites.length > 0 && prerequisites.every((item) => satisfied.has(item));
      if (allSatisfied) injuryBeginTarget.append(makeOption(injury.injury_id, label));
    });
    if (active.some((injury) => injury.injury_id === previousTarget)) {
      injuryTreatmentTarget.value = previousTarget;
    }
    if ([...injuryBeginTarget.options].some((option) => option.value === previousBegin)) {
      injuryBeginTarget.value = previousBegin;
    }
    if ([...injuryCompleteTarget.options].some((option) => option.value === previousComplete)) {
      injuryCompleteTarget.value = previousComplete;
    }
    populateSelectedInjuryConditions();
    populateTreatmentItemOptions();
  }

  function populateTreatmentItemOptions() {
    if (!injuryItemTarget || !injuryItemCondition || !injuryItemId) return;
    const injury = (playerReadModel?.character_sheet?.condition?.injuries || [])
      .find((entry) => entry?.injury_id === injuryItemTarget.value);
    const satisfied = new Set(injury?.satisfied_treatment_conditions || []);
    const conditions = (injury?.treatment_conditions || []).filter((condition) => !satisfied.has(condition));
    const makeOption = (value, label) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      return option;
    };
    const previousCondition = injuryItemCondition.value;
    const previousItem = injuryItemId.value;
    injuryItemCondition.replaceChildren(makeOption("", conditions.length ? "약재로 수행할 조건 선택" : "남은 치료 조건 없음"));
    conditions.forEach((condition) => injuryItemCondition.append(makeOption(condition, condition)));
    injuryItemCondition.disabled = conditions.length === 0;
    if (conditions.includes(previousCondition)) injuryItemCondition.value = previousCondition;
    const heldItems = playerReadModel?.inventory?.held || [];
    const supportedItems = heldItems.filter((item) =>
      item && item.item_id && item.holder_id === playerReadModel?.character_sheet?.identity?.character_id
      && Array.isArray(item.effect?.treatment_conditions)
      && item.effect.treatment_conditions.includes(injuryItemCondition.value)
    );
    injuryItemId.replaceChildren(makeOption("", supportedItems.length ? "사용할 약재 선택" : "조건에 맞는 보유 약재 없음"));
    supportedItems.forEach((item) => injuryItemId.append(makeOption(item.item_id, `${item.name} ×${item.quantity}`)));
    injuryItemId.disabled = supportedItems.length === 0;
    if (supportedItems.some((item) => item.item_id === previousItem)) injuryItemId.value = previousItem;
  }

  function populateSelectedInjuryConditions() {
    if (!injuryTreatmentCondition || !injuryTreatmentTarget) return;
    const injury = (playerReadModel?.character_sheet?.condition?.injuries || [])
      .find((item) => item?.injury_id === injuryTreatmentTarget.value);
    const satisfied = new Set(injury?.satisfied_treatment_conditions || []);
    const conditions = (injury?.treatment_conditions || []).filter((item) => !satisfied.has(item));
    injuryTreatmentCondition.replaceChildren();
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = conditions.length ? "수행할 치료 조건 선택" : "남은 치료 조건 없음";
    injuryTreatmentCondition.append(placeholder);
    conditions.forEach((condition) => {
      const option = document.createElement("option");
      option.value = condition;
      option.textContent = condition;
      injuryTreatmentCondition.append(option);
    });
    injuryTreatmentCondition.disabled = conditions.length === 0;
  }

  function renderGameDashboard() {
    const dashboard = playerReadModel?.dashboard || {};
    const identity = playerReadModel?.character_sheet?.identity || {};
    const cultivation = playerReadModel?.character_sheet?.cultivation || {};
    const stats = playerReadModel?.character_sheet?.growth?.core_stats || {};
    const loc = identity.location;
    const location = typeof loc === "string" ? loc : loc?.label || loc?.location_name || loc?.location_id || "위치 정보 없음";
    const character = dashboard.character || {};
    const make = (tag, cls, value) => {
      const el = document.createElement(tag);
      if (cls) el.className = cls;
      el.textContent = value == null || value === "" ? "—" : String(value);
      return el;
    };
    const appendResource = (root, label, current, maximum, tone) => {
      const card = make("section", "game-resource game-resource-" + tone, "");
      const head = make("div", "game-resource-head", "");
      head.append(make("span", "game-resource-label", label));
      head.append(make("strong", "game-resource-value", (current ?? "—") + (maximum != null ? " / " + maximum : "")));
      card.append(head);
      if (Number.isFinite(current) && Number.isFinite(maximum) && maximum > 0) {
        const track = make("div", "game-resource-track", "");
        const fill = make("span", "game-resource-fill", "");
        fill.style.width = Math.max(0, Math.min(100, current / maximum * 100)) + "%";
        track.append(fill);
        card.append(track);
      }
      root.append(card);
    };
    playerDataContent.replaceChildren();
    playerDataContent.classList.remove("readable-panel");
    playerDataDescription.textContent = "주인공의 실제 상태와 현재 세계 기록입니다. 이 화면의 수치와 시각은 로컬 정본 엔진에서 읽어옵니다.";

    const scene = make("section", "game-scene", "");
    const sceneTop = make("div", "game-scene-topline", "");
    sceneTop.append(make("span", "game-scene-kicker", "강호의 세계"));
    sceneTop.append(make("span", "game-scene-clock", dashboard.world_clock?.datetime || "시각 정보 없음"));
    scene.append(sceneTop);
    scene.append(make("h3", "game-scene-title", location));
    const faction = identity.faction;
    const factionLabel = typeof faction === "string" ? faction : faction?.name || faction?.label || "";
    const meta = [identity.origin, factionLabel].filter(value => typeof value === "string" && value.trim());
    scene.append(make("p", "game-scene-subtitle", meta.length ? meta.join(" · ") : "현재 위치"));
    scene.append(make("p", "game-scene-copy", "눈앞의 풍경과 주변 인물의 움직임을 살피십시오. 강호의 소문과 의뢰는 직접 듣거나 확인한 뒤에야 기록에 남습니다."));
    
    const hero = make("section", "game-character-card", "");
    const identityBlock = make("div", "game-character-identity", "");
    identityBlock.append(make("span", "game-character-label", "주인공"));
    identityBlock.append(make("div", "game-character-name", identity.name || character.name || "이름 정보 없음"));
    const characterMeta = [identity.age != null ? identity.age + "세" : "", identity.gender || "", cultivation.realm || "", cultivation.realm_stage || ""].filter(Boolean);
    identityBlock.append(make("p", "game-character-meta", characterMeta.join(" · ") || "확인된 신상 정보가 없습니다."));
    hero.append(identityBlock);

    const resources = make("div", "game-resource-grid", "");
    appendResource(resources, "기혈 · HP", cultivation.hp, cultivation.max_hp, "hp");
    appendResource(resources, "내력 · MP", cultivation.mp, cultivation.max_mp, "mp");
    hero.append(resources);

    const statsCard = make("section", "game-info-card game-ability-card", "");
    const statsHeading = make("div", "game-section-heading", "");
    statsHeading.append(make("span", "game-section-kicker", "CHARACTER"));
    statsHeading.append(make("h4", "", "기본 능력"));
    statsCard.append(statsHeading);
    const grid = make("div", "game-stat-grid", "");
    const statLabels = { STR:"근력", AGI:"민첩", STA:"체력", DUR:"내구", SENSE:"감각" };
    for (const key of ["STR", "AGI", "STA", "DUR", "SENSE"]) {
      const item = make("div", "game-stat", "");
      item.append(make("span", "", statLabels[key]));
      item.append(make("strong", "", stats[key] ?? "—"));
      grid.append(item);
    }
    statsCard.append(grid);

    const summary = make("section", "game-summary-grid", "");
    const currency = Number.isFinite(character.currency_wen) ? character.currency_wen.toLocaleString("ko-KR") + "문" : "—";
    const summaryItems = [
      ["보유 화폐", currency],
      ["진행 중 임무", dashboard.quests?.active ?? 0],
      ["보유 물품", dashboard.inventory?.held_item_quantity ?? 0],
      ["진행 중 전투", dashboard.active_combat_count ?? 0]
    ];
    for (const [label, value] of summaryItems) {
      const item = make("div", "game-summary-item", "");
      item.append(make("span", "", label), make("strong", "", value));
      summary.append(item);
    }

    playerDataContent.append(scene);
    playerDataContent.append(hero, statsCard, summary);
  }

  const fieldLabels = {
    character_name:"이름",name:"이름",age:"나이",gender:"성별",location:"현재 위치",location_name:"장소",
    realm:"경지",cultivation_realm:"경지",talent:"재능",constitution:"체질",yin_yang:"음양 성향",
    weapon:"무기",weapon_name:"무기",currency:"보유 은자",currency_wen:"보유 은자",hp:"기혈",mp:"내력",ap:"행동력",
    max_hp:"최대 기혈",max_mp:"최대 내력",level:"단계",experience:"경험치",xp:"경험치",
    STR:"근력",AGI:"민첩",STA:"체력",DUR:"내구",SENSE:"감각",
    id:"기록 식별번호",npc_id:"인물 식별번호",item_id:"물품 식별번호",quest_id:"의뢰 식별번호",martial_art_id:"무공 식별번호",
    messages:"서신·대화 기록",known_information:"확인한 정보",travel_records:"이동 기록",route_destinations:"이동 가능한 목적지",
    available_quests:"수락 가능한 의뢰",participation_journal:"의뢰 참여 기록",public_rumors:"공개된 소문",public_factions:"공개 세력",
    public_npc_profiles:"확인된 인물",family_history:"가문 기록",chronicle:"주인공 연대기",player_schedule:"주인공 일정",
    information_id:"정보 기록 번호",request_id:"의뢰 번호",visibility:"공개 범위",verified:"확인 상태",
    title:"명칭",label:"명칭",description:"설명",status:"상태",state:"상태",type:"종류",category:"분류",
    quantity:"수량",count:"수량",weight:"무게",price:"가격",amount:"수량",created_at:"생성 시각",
    tick:"세계 시각",world_tick:"세계 시각",day:"일자",shijin:"시진",world_clock:"세계 시각",
    owner:"소유자",holder:"보유자",recipient:"받는 사람",sender:"보낸 사람",relationship:"관계",
    reputation:"명성",favorability:"호감도",trust:"신뢰",injury:"부상",condition:"상태·조건",
    reward:"보상",rewards:"보상",items:"물품",held:"보유 물품",owned:"소유 물품",
    participants:"참여 인물",members:"구성원",records:"기록",history:"이력",events:"사건",
    notes:"비고",note:"비고",reason:"사유",result:"결과",outcome:"판정 결과"
  };
  function humanizeField(key) {
    const labels = { region:"권역",place:"장소",information_status:"정보 확인 상태",information_confidence:"정보 신뢰도",background:"출신 배경",faction:"소속 세력",starting_currency_wen:"초기 보유 은자",granted_item_ids:"지급 물품",deadline:"기한",quantity:"수량",weight_kg:"무게",weight:"무게",item_type:"물품 종류",item_category:"물품 분류",quality:"품질",grade:"등급",rarity:"희귀도",effects:"효과",effect:"효과",bonuses:"능력 보정",penalties:"불이익",requirements:"요구 조건",owner_id:"소유자",holder_id:"보유자",current_location:"현재 위치",acquired_at:"획득 시점",source:"출처",source_type:"획득 경위",confidence:"신뢰도",injuries:"부상",status_conditions:"신체 상태",severity:"심각도",body_part:"부위",recovery_status:"회복 상태",treatment_conditions:"치료 조건",duration:"지속 시간",martial_art:"무공",technique:"초식",weapon_type:"무기 종류",weapon_weight_kg:"무기 무게",clothing_name:"의복",training_name:"기초 수련",starting_location:"시작 위치",starting_region:"출신 권역",created_by:"생성 주체",schema_version:"자료 버전" };
    return fieldLabels[key] || labels[key] || ({
      type:"분류",category:"분류",quantity:"수량",count:"수량",weight:"무게",weight_kg:"무게",
      quality:"품질",grade:"등급",rarity:"희귀도",condition:"상태",description:"설명",
      effect:"효과",effects:"효과",value:"가치",price:"가격",owner:"소유자",holder:"보유자",
      location:"위치",status:"상태",name:"명칭",title:"명칭",injury_id:"부상 기록",
      item_id:"물품",created_at:"생성 시점",updated_at:"갱신 시점",source_id:"출처 기록"
    }[key]) || "기타";
  }
  function renderReadableValue(value, key = "", depth = 0) {
    const wrap = document.createElement("div");
    wrap.className = depth === 0 ? "readable-section" : "readable-nested";
    if (/^(granted_item_ids|item_ids|record_ids|source_ids|npc_ids|character_ids)$/i.test(key)
        || /(^|_)(id|uuid)(s)?$/i.test(key) || key === "id"
        || (typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(value))
        || (Array.isArray(value) && value.length && value.every(item => typeof item === "string" && /^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(item)))) {
      wrap.classList.add("readable-identifier");
      return wrap;
    }
    if (value === null || value === undefined || value === "") {
      const empty = document.createElement("p"); empty.className = "readable-empty"; empty.textContent = "기록 없음"; wrap.append(empty); return wrap;
    }
    if (Array.isArray(value)) {
      if (!value.length) { const empty=document.createElement("p"); empty.className="readable-empty"; empty.textContent="아직 기록된 항목이 없습니다."; wrap.append(empty); return wrap; }
      const list=document.createElement("div"); list.className="readable-list";
      value.forEach((item,index) => {
        const card=document.createElement("article");
        const isItemCollection = /item|inventory|owned|held|equipment|weapon|martial.?arts|skill|technique|물품|장비|무공/i.test(key);
        const isCharacterCollection = /character_codex|public_npc_profiles|npc_codex|character_profiles/i.test(key);
        card.className = (isItemCollection || isCharacterCollection) ? "readable-item readable-item-card" : "readable-item";
        if ((isItemCollection || isCharacterCollection) && item && typeof item === "object") {
          const art = document.createElement("div");
          art.className = "readable-item-art";
          art.setAttribute("aria-label", isCharacterCollection ? "인물 초상화" : "물품 이미지");
          card.append(art);
          if (isCharacterCollection) void attachCharacterImage(art, item);
          else void attachItemImage(art, item);
        }
        const heading=document.createElement("h4");
        const candidate=item && typeof item==="object" ? (item.name || item.title || item.subject || item.quest_name || item.person_name || item.location_name || item.display_name) : null;
        heading.textContent=String(candidate || (value.length>1 ? (humanizeField(key) || "기록")+" "+(index+1) : humanizeField(key)));
        card.append(heading);
        if(item && typeof item==="object") {
          Object.entries(item)
            .filter(([k,v]) => !["name","title","label","display_name","id","uuid","item_id","owner_id","holder_id","created_at","updated_at","source","source_ref","source_path","provenance","created_by","schema_version"].includes(k)
              && !/(^|_)(id|uuid)$/.test(k)
              && !/^(granted_item_ids|record_id|source_id|schema_version|created_by)$/i.test(k)
              && v !== null && v !== undefined && v !== ""
              && !(typeof v === "string" && ["docs/","app/","tests/","scripts/"].some(prefix => v.startsWith(prefix)))
              && !(typeof v === "string" && candidate && displayGameValue(v) === displayGameValue(candidate))).forEach(([k,v])=>card.append(renderReadableValue(v,k,depth+1)));
        } else {
          const p=document.createElement("p"); p.className="readable-value"; p.textContent=displayGameValue(item); card.append(p);
        }
        list.append(card);
      });
      wrap.append(list); return wrap;
    }
    if (typeof value === "object") {
      const entries=Object.entries(value);
      if(!entries.length){const empty=document.createElement("p");empty.className="readable-empty";empty.textContent="기록 없음";wrap.append(empty);return wrap;}
      const grid=document.createElement("div");grid.className="readable-fields";
      for(const [childKey,childValue] of entries){
        if (childValue === null || childValue === undefined || childValue === "") continue;
        if (/(^|_)(id|uuid)(s)?$/i.test(childKey) || /(^|_)(item_ids|granted_item_ids|record_ids|source_ids)$/i.test(childKey) || (typeof childValue === "string" && /^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(childValue)) || ["id","uuid","granted_item_ids","schema_version","created_at","updated_at"].includes(childKey)) continue;
        const field=document.createElement("section");field.className="readable-field";
        if (/(^|_)(id|uuid)$/.test(childKey)) field.classList.add("readable-id-field");
        const label=document.createElement("span");label.className="readable-label";label.textContent=humanizeField(childKey);field.append(label);
        if(childValue && typeof childValue==="object") field.append(renderReadableValue(childValue,childKey,depth+1));
        else {const val=document.createElement("strong");val.className="readable-value";val.textContent=typeof childValue==="boolean"?(childValue?"예":"아니오"):displayGameValue(childValue);field.append(val);}
        grid.append(field);
      }
      wrap.append(grid); return wrap;
    }
    const p=document.createElement("p");p.className="readable-value";p.textContent=displayGameValue(value);wrap.append(p);return wrap;
  }
  function itemImageQuery(item) {
    const name = String(item?.name || item?.title || item?.display_name || item?.item_name || "");
    const type = String(item?.type || item?.category || item?.item_type || "");
    const label = name + " " + type;
    if (/목봉|봉|곤|staff|gun/i.test(label)) return 'Chinese wuxia manhua webtoon staff weapon hand drawn illustration single object isolated white background';
    if (/검|도|칼|sword|blade|jian|dao/i.test(label)) return 'Chinese wuxia manhua webtoon sword weapon hand drawn illustration single object isolated white background';
    if (/창|모|spear|qiang/i.test(label)) return 'Chinese wuxia manhua webtoon spear halberd weapon hand drawn illustration single object isolated white background';
    if (/책|비급|서책|두루마리|manual|scroll/i.test(label)) return 'Chinese wuxia manhua webtoon hand drawn martial arts manual scroll illustration single object isolated white background';
    if (/약|환|단약|영약|herb|pill|elixir/i.test(label)) return 'Chinese wuxia manhua hand drawn medicine pill herb jar illustration single object isolated white background';
    if (/갑옷|의복|옷|armor|clothing/i.test(label)) return 'Chinese wuxia webtoon hand drawn traditional armor robe item illustration single object plain background';
    if (/무공|초식|심법|martial.?arts|technique|skill/i.test(label + ' ' + type)) return 'Chinese martial arts manual hand drawn illustrated sequence diagram traditional wuxia technique';
    return 'Chinese wuxia manhua webtoon hand drawn ' + (type || 'artifact') + ' item illustration single object isolated white background ' + name;
  }
  const itemImageCache = new Map();
  const itemImagePrefix = "wuxia-rpg-item-image-v8:";
  function readItemImage(item) {
    const id = String(item?.item_id || item?.id || item?.uuid || item?.name || item?.title || "");
    if (!id) return null;
    try {
      const raw = localStorage.getItem(itemImagePrefix + encodeURIComponent(id));
      const photo = raw && JSON.parse(raw);
      return photo?.src?.startsWith("https://") && photo?.page?.startsWith("https://") && photo?.licenseUrl?.startsWith("https://") ? photo : null;
    } catch { return null; }
  }
  function scoreItemImage(page, item) {
    const title = (String(page.title || "")+" "+String(page.tags || "")).toLowerCase();
    const label = String(item?.name || item?.title || item?.display_name || "");
    let score = 0;
    if (/목봉|봉|곤|staff/i.test(label) && /staff|staffs|cudgel|club|baton|곤봉|목봉/i.test(title)) score += 100;
    if (/검|도|sword|blade/i.test(label) && /sword|jian|dao|刀|劍|剑/i.test(title)) score += 100;
    if (/창|spear|qiang/i.test(label) && /spear|qiang|槍|枪|矛/i.test(title)) score += 100;
    if (/책|비급|서책|scroll|manual/i.test(label) && /book|scroll|manual|manuscript|calligraphy|古籍|武備志/i.test(title)) score += 80;
    if (/약|환|영약|herb|pill|elixir/i.test(label) && /herb|medicine|pill|porcelain|药|藥/i.test(title)) score += 80;
    if (/wubei|武備志|muyed|도보통지|historical|antique|traditional/i.test(title)) score += 25;
    if (/manhua|webtoon|manga|comic|hand.?drawn|illustration|drawing|concept.?art|character.?design|game.?art/i.test(title)) score += 75;
    if (/painting|artwork|woodblock|print|scroll|mural|digital.?art/i.test(title)) score += 25;
    if (/3d|render|photograph|photography|photo|realistic|replica|cosplay|toy|logo|icon|clip.?art|vector|screenshot|interface|ui.?asset|collection|weapon.?set|multiple.?weapons/i.test(title)) score -= 160;
    if (/isolated|white.?background|transparent|single.?weapon|weapon.?design/i.test(title)) score += 20;
    const info = page.imageinfo?.[0] || {}, width = Number(info.width || 0), height = Number(info.height || 0);
    if (width >= 900 || height >= 900) score += 25;
    else if (width < 400 || height < 400) score -= 40;
    return score;
  }
  function bundledItemIllustration(item) {
    const name = String(item?.name || item?.title || item?.display_name || item?.item_name || "");
    if (!/목봉/.test(name)) return null;
    const stylesheet = document.querySelector('link[rel="stylesheet"][href*="styles.css"]');
    const base = stylesheet?.href || document.baseURI;
    return { src: new URL("assets/items/low-grade-wooden-staff.webp", base).href, bundled: true, title: "목봉 삽화" };
  }
  async function attachItemImage(container, item) {
    const identity = String(item?.item_id || item?.id || item?.uuid || item?.name || item?.title || "");
    const key = itemImagePrefix + encodeURIComponent(identity);
    const label = String(item?.name || item?.title || item?.display_name || "무협 물품");
    container.textContent = "삽화 확인 중";
    container.classList.add("image-loading");
    try {
      let photo = bundledItemIllustration(item) || itemImageCache.get(key) || readItemImage(item);
      if (!photo) {
        const type = String(item?.type || item?.category || item?.item_type || "");
        const queries = [...new Set([
          itemImageQuery(item),
          /목봉|봉|곤|staff/i.test(label + type) ? "Chinese wuxia manhua hand drawn staff weapon prop single object white background" : "",
          /검|도|sword|blade/i.test(label + type) ? "Chinese wuxia webtoon sword prop hand drawn isolated white background" : "",
          /창|극|spear|halberd|qiang/i.test(label + type) ? "Chinese wuxia manhua spear halberd prop drawing isolated white background" : "",
          /책|비급|서책|scroll|manual/i.test(label + type) ? "Chinese antique martial arts manual woodblock book" : "",
          "Chinese wuxia manhua webtoon hand drawn " + (type || "martial arts object") + " item illustration single object plain background " + label
        ].filter(Boolean))];
        photo=await findOpenverseIllustration(queries.map(q=>q+" wuxia game concept art manhua illustration"),page=>scoreItemImage({title:page.title,imageinfo:page.imageinfo,tags:page.tags},item),20);
        if (!photo) photo=await findCommonsIllustration(queries, page=>scoreItemImage(page,item),0);
        if (!photo) throw new Error("historical image not found");
        itemImageCache.set(key,photo);
        try { localStorage.setItem(key,JSON.stringify(photo)); } catch {}
      } else itemImageCache.set(key,photo);
      if (!container.isConnected) return;
      const image=document.createElement("img");
      image.src=photo.src; image.alt=label; image.loading=photo.bundled ? "eager" : "lazy"; image.referrerPolicy="no-referrer";
      image.onerror=()=>{ container.remove(); itemImageCache.delete(key); try { localStorage.removeItem(key); } catch {} };
      if (photo.bundled) {
        container.replaceChildren(image);
        container.classList.remove("image-loading");
        container.classList.add("bundled-item-art");
      } else {
        const credit=document.createElement("a");
        credit.href=photo.page; credit.target="_blank"; credit.rel="noopener noreferrer";
        credit.textContent="그림 출처 · "+(photo.artist||"작가 정보")+(photo.provider?" · "+photo.provider:"")+(photo.title?" · "+photo.title:"");
        const caption=document.createElement("small");caption.className="image-credit";
        caption.append(credit);appendLicenseCredit(caption,photo);
        container.replaceChildren(image,caption);
        container.classList.remove("image-loading");
      }
    } catch {
      // Do not substitute a decorative placeholder or an unrelated object image.
      if (container.isConnected) container.remove();
    }
  }


  const characterImageCache = new Map();
  // Refresh cached portraits after correcting English gender-token matching.
  const characterImagePrefix = "wuxia-rpg-character-image-v6:";
  function scoreCharacterImage(page, person = {}) {
    const title = (String(page.title || "")+" "+String(page.tags || "")).toLowerCase();
    const gender = String(person?.gender || person?.sex || "");
    const female = /여성|여자|여인|\b(?:female|woman|girl)\b/i.test(gender);
    const male = /남성|남자|남인|\b(?:male|man|boy)\b/i.test(gender);
    let score = 0;
    if (/manhua|webtoon|manga|comic|hand.?drawn|illustration|drawing|concept.?art|character.?design|game.?art/i.test(title)) score += 75;
    if (/painting|artwork|woodblock|mural|scroll|portrait|print|digital.?art/i.test(title)) score += 20;
    if (/\b(?:woman|female|lady|swordswoman)\b|武女|女俠|女侠|仕女|美人/i.test(title)) score += female ? 45 : male ? -45 : 10;
    if (/\b(?:man|male|gentleman|swordsman|warrior)\b|俠客|侠客|武者|劍客|剑客/i.test(title)) score += male ? 40 : female ? -40 : 10;
    if (/sword|sabre|martial|武術|武术|劍|剑|刀/i.test(title)) score += 25;
    if (/photograph|photography|photo|selfie|photorealistic|3d|render|statue|sculpture|cosplay|modern|logo|screenshot|interface|stock.?photo/i.test(title)) score -= 160;
    const role = String(person?.role || person?.occupation || person?.identity || person?.title || person?.position || "").toLowerCase();
    const faction = String(person?.sect || person?.faction || person?.clan || person?.organization || "").toLowerCase();
    const weapon = String(person?.weapon || person?.preferred_weapon || person?.weapon_type || "").toLowerCase();
    for (const term of [role, faction, weapon]) {
      if (term.length >= 2 && title.includes(term)) score += 12;
    }
    const info = page.imageinfo?.[0] || {};
    if (Math.max(Number(info.width || 0),Number(info.height || 0)) >= 900) score += 20;
    if (Math.min(Number(info.width || 0),Number(info.height || 0)) < 350) score -= 35;
    return score;
  }
  function reusableCommonsLicense(meta = {}) {
    const name = String(meta.LicenseShortName?.value || "").replace(/<[^>]*>/g,"").trim();
    const url = String(meta.LicenseUrl?.value || "").replace(/<[^>]*>/g,"").trim();
    const approved = /^(?:CC0(?:\s|$)|CC BY(?:-SA)?(?:\s|$)|Public domain(?:\s|$)|PDM(?:\s|$)|PD(?:-|\s|$))/i.test(name);
    if (!approved) return null;
    if (!/^https:\/\//i.test(url) && !/^(?:Public domain|PDM|PD(?:-|\b))/i.test(name)) return null;
    return {name, url};
  }

  function appendLicenseCredit(parent, photo) {
    parent.append(document.createTextNode(" · "));
    if (photo.licenseUrl) {
      const license = document.createElement("a");
      license.href = photo.licenseUrl;
      license.target = "_blank";
      license.rel = "noopener noreferrer";
      license.textContent = photo.license;
      parent.append(license);
    } else {
      parent.append(document.createTextNode(photo.license || "Public domain"));
    }
  }

  async function findCommonsIllustration(queries, scorer, minimumScore = 0) {
    for (const query of [...new Set(queries.filter(Boolean))]) {
      try {
        const params = new URLSearchParams({action:"query",generator:"search",gsrsearch:query,gsrnamespace:"6",gsrlimit:"50",prop:"imageinfo",iiprop:"url|extmetadata|size",iiurlwidth:"1400",format:"json",origin:"*"});
        const response = await fetch("https://commons.wikimedia.org/w/api.php?" + params.toString(), {headers:{"Accept":"application/json"}}); if (!response.ok) continue;
        const data = await response.json();
        const candidates = Object.values(data.query?.pages || {}).filter(page => { const info=page.imageinfo?.[0]; return info?.thumburl?.startsWith("https://upload.wikimedia.org/") && info?.descriptionurl?.startsWith("https://commons.wikimedia.org/") && reusableCommonsLicense(info.extmetadata||{}) && Math.max(Number(info.width||0),Number(info.height||0))>=600; }).sort((x,y)=>scorer(y)-scorer(x));
        if (!candidates.length || scorer(candidates[0]) < minimumScore) continue;
        const chosen=candidates[0], info=chosen.imageinfo[0], meta=info.extmetadata||{}, license=reusableCommonsLicense(meta);
        return {src:info.thumburl,page:info.descriptionurl,title:String(chosen.title||"").replace(/^File:/,""),artist:String(meta.Artist?.value||"").replace(/<[^>]*>/g,"").trim(),license:license.name,licenseUrl:license.url};
      } catch { /* Try the next descriptive search phrase. */ }
    } return null;
  }

  // Search a multi-source catalogue of openly licensed illustrations before the Commons fallback.
  // Commercial-safe filters deliberately exclude NC and ND material.
  async function findOpenverseIllustration(queries, scorer, minimumScore = 0) {
    for (const query of [...new Set(queries.filter(Boolean))]) {
      try {
        const params = new URLSearchParams({q:query,license:"cc0,by,by-sa,pdm",license_type:"commercial",page_size:"30",mature:"false",filter_dead:"true",extension:"jpg,jpeg,png,webp"});
        const response = await fetch("https://api.openverse.org/v1/images/?"+params.toString(),{headers:{"Accept":"application/json"}});
        if (!response.ok) continue;
        const data = await response.json();
        const candidates=(data.results||[]).filter(item=>
          item.thumbnail?.startsWith("https://") && item.foreign_landing_url?.startsWith("https://")
          && item.license_url?.startsWith("https://")
          && ["cc0","by","by-sa","pdm"].includes(String(item.license||"").toLowerCase())
          && Math.max(Number(item.width||0),Number(item.height||0))>=600
          && !item.mature
        ).map(item=>({
          title:String(item.title||""),
          imageinfo:{width:Number(item.width||0),height:Number(item.height||0)},
          tags:(item.tags||[]).map(tag=>tag.name).join(" "),
          raw:item
        })).sort((a,b)=>scorer(b)-scorer(a));
        if (!candidates.length || scorer(candidates[0])<minimumScore) continue;
        const chosen=candidates[0], item=chosen.raw;
        return {
          src:item.thumbnail,page:item.foreign_landing_url,detailUrl:item.detail_url,
          title:chosen.title,artist:String(item.creator||""),provider:String(item.source||item.provider||"Openverse"),
          license:String(item.license||"").toUpperCase()+(item.license_version?" "+item.license_version:""),
          licenseUrl:item.license_url,attribution:String(item.attribution||"")
        };
      } catch { /* Continue with another targeted query or the Commons fallback. */ }
    }
    return null;
  }
  async function attachCharacterImage(container, person) {
    const name=String(person?.name||person?.person_name||person?.display_name||person?.title||"강호 인물").trim();
    const identity=String(person?.npc_id||person?.character_id||person?.person_id||person?.id||name), key=characterImagePrefix+encodeURIComponent(identity);
    try {
      let photo=characterImageCache.get(key);
      if (!photo) { try { photo=JSON.parse(localStorage.getItem(key)||"null"); } catch {} }
      if (!photo?.src?.startsWith("https://") || !photo?.page?.startsWith("https://") || !photo?.licenseUrl?.startsWith("https://")) photo=null;
      if (!photo) {
        const gender=String(person?.gender||person?.sex||"");
        const role=String(person?.role||person?.occupation||person?.identity||person?.title||person?.position||"");
        const faction=String(person?.sect||person?.faction||person?.clan||person?.organization||"");
        const weapon=String(person?.weapon||person?.preferred_weapon||person?.weapon_type||"");
        const female=/여|female|woman/i.test(gender);
        const age=Number(person?.age||person?.age_years||person?.years_old||0);
        const elder=age>=60||/원로|장문인|노승|노고수|태상|elder|senior master|abbot/i.test(role);
        const styleQuery=elder
          ? "Chinese wuxia manhua elderly martial arts master portrait hand drawn mature face varied hair and beard plain background"
          : female
            ? "Chinese wuxia webtoon elegant adult woman portrait refined purple blue hanfu delicate ornaments hand drawn clean line art plain background"
            : "Chinese wuxia webtoon calm mature adult male portrait refined blue white teal hanfu hand drawn clean line art plain background";
        const queries=[
          styleQuery+" "+name,
          "Chinese wuxia manhua webtoon game character portrait hand drawn illustration "+name+" single character plain background",
          "Chinese martial arts webtoon comic character design "+name+" portrait illustration",
          "Chinese wuxia RPG 2D game concept art hand painted character portrait "+name,
          [faction,role,weapon,female?"female":"male","Chinese historical martial arts character illustration"].filter(Boolean).join(" "),
          [role,weapon,female?"Chinese woman":"Chinese man","traditional Chinese martial arts illustration"].filter(Boolean).join(" ")
        ];
        photo=await findOpenverseIllustration(queries.map(q=>q+" wuxia character illustration manhua game concept art"),page=>scoreCharacterImage(page,person),35);
        if (!photo) photo=await findCommonsIllustration(queries,page=>scoreCharacterImage(page,person),20);
        if (!photo) throw new Error("No sufficiently relevant reusable character illustration");
        characterImageCache.set(key,photo); try { localStorage.setItem(key,JSON.stringify(photo)); } catch {}
      }
      // Cached results can resolve before renderReadableValue appends the card to the DOM.
      await Promise.resolve();
      if (!container.isConnected) return;
      const image=document.createElement("img"); image.src=photo.src; image.alt=name+" 인물 삽화"; image.loading="lazy"; image.decoding="async"; image.referrerPolicy="no-referrer";
      image.onerror=()=>{container.replaceChildren();container.classList.add("image-unavailable");characterImageCache.delete(key);try{localStorage.removeItem(key);}catch{}};
      const credit=document.createElement("a");credit.href=photo.page;credit.target="_blank";credit.rel="noopener noreferrer";credit.textContent="그림 출처";
      const caption=document.createElement("small");caption.className="image-credit";caption.append(credit,document.createTextNode(" · "+(photo.artist||"작가 정보")));appendLicenseCredit(caption,photo);
      container.classList.remove("image-unavailable","generated-character-art");container.classList.add("web-character-art");container.replaceChildren(image,caption);
    } catch { container.replaceChildren();container.classList.add("image-unavailable");container.setAttribute("aria-hidden","true"); }
  }
  const sceneImageCache = new Map();
  // Bump cache because prior versions mapped several panels to unrelated scenes.
  const sceneImageStoragePrefix = "wuxia-rpg-context-image-v8:";
  let sceneImageRequest = 0;
  function getSceneImageCacheKey(index) {
    const identity = playerReadModel?.character_sheet?.identity || {};
    const location = identity.location;
    const locationId = typeof location === "string"
      ? location
      : location?.location_id || location?.id || location?.label || location?.location_name || location?.place || "unknown-location";
    // Keep a stable image for the same game panel at the same canonical location,
    // including after reloads. A different location gets its own image record.
    return sceneImageStoragePrefix + encodeURIComponent(String(index) + "|" + String(locationId));
  }
  function readStoredSceneImage(key) {
    try {
      const raw = window.localStorage.getItem(key);
      if (!raw) return null;
      const photo = JSON.parse(raw);
      // Openverse and Wikimedia Commons both provide reusable, attributed
      // illustrations. Accept either provider after reload so the chosen image
      // remains stable for this canonical location/panel.
      const validSource = typeof photo.src === "string" && photo.src.startsWith("https://");
      const validPage = typeof photo.page === "string" && photo.page.startsWith("https://");
      const validLicense = typeof photo.licenseUrl === "string" && photo.licenseUrl.startsWith("https://");
      if (!validSource || !validPage || !validLicense) return null;
      return photo;
    } catch { return null; }
  }
  function storeSceneImage(key, photo) {
    try { window.localStorage.setItem(key, JSON.stringify(photo)); } catch { /* Storage may be disabled or full. */ }
  }
  async function renderContextImage(index) {
    const requestId = ++sceneImageRequest;
    const target = playerDataContent;
    target.querySelector(".game-context-image")?.remove();
    target.querySelector(".game-context-image-fallback")?.remove();
    if (!playerReadModel || playerGameEnded) return;
    const location = playerReadModel.character_sheet?.identity?.location;
    const locationName = typeof location === "string" ? location : location?.label || location?.location_name || location?.place || location?.location_id || "";
    // The 29 panels are not interchangeable scenes. Only panels with a useful
    // visual context receive a background; metadata-only panels stay uncluttered.
    const imageTopics = {
      0: "Chinese wuxia webtoon game background art lively ancient village street wooden shops market illustration",
      2: "Chinese wuxia illustrated traditional medicine clinic apothecary interior herbal treatment room 2D manhua background",
      3: "Chinese martial arts manual hand drawn illustrated sequence diagram traditional wuxia technique training courtyard",
      4: "Chinese wuxia weapons workshop illustrated game environment racks of swords armor and traditional equipment",
      5: "Chinese wuxia inventory still life illustrated table with medicine pills herbs scrolls jade tokens and travel supplies",
      6: "Chinese wuxia manhua lively ancient Chinese street with distinct adult NPCs merchants travelers and martial artists",
      7: "Chinese martial arts manual hand drawn illustrated sequence diagram traditional wuxia techniques and forms",
      8: "Chinese wuxia equipment display traditional sword saber spear armor robes and crafted gear illustration",
      9: "Chinese wuxia mountain village regional environment concept art ancient China river valley and settlement",
      10: "Chinese wuxia webtoon quiet tea house meeting two people across a wooden table illustrated scene",
      11: "Chinese wuxia duel scene hand drawn manhua panel traditional martial artists in combat",
      12: "ancient Chinese martial clan ancestral hall illustrated background sect courtyard banners and gate",
      13: "ancient Chinese jianghu mission notice board public quest postings wooden inn wall illustration",
      14: "ancient Chinese jianghu market street lively daily life game background merchants stalls and travelers",
      15: "traditional Chinese tea house interior webtoon background illustration warm NPC conversation setting",
      17: "Chinese wuxia cultivation training courtyard martial artist practicing forms under trees illustrated 2D background",
      18: "ancient Chinese jianghu market street lively daily life game background busy merchants bargaining",
      19: "Chinese wuxia mountain pass travel road 2D illustrated background winding path bridge and distant inn",
      20: "ancient Chinese martial arts wanted notice illustrated paper public proclamation on town wall",
      21: "traditional Chinese courtyard daily life webtoon background art household activity and daily schedule",
      22: "Chinese wuxia battle preparation tactical scene martial artists facing opponents in mountain pass 2D illustration",
      23: "traditional Chinese blacksmith workshop sword forging manhua background glowing forge and tools",
      24: "Chinese antique appraisal room illustrated table with jade artifact porcelain scroll and magnifying loupe",
      25: "Chinese wuxia hidden mountain temple secret realm cave entrance misty cliffs illustrated background",
      26: "ancient Chinese letter calligraphy wax seal correspondence desk inkstone and bamboo slips illustrated scene"
    };
    const topic = imageTopics[index];
    if (!topic) return;
    const query = [topic, locationName].filter(Boolean).join(" ");
    const cacheKey = getSceneImageCacheKey(index);
    try {
      let photo = sceneImageCache.get(cacheKey) || readStoredSceneImage(cacheKey);
      if (!photo) {
        const sceneQueries=[query+" hand drawn wuxia manhua webtoon 2D game background illustration",query+" Chinese wuxia webtoon environment concept art painterly 2D illustration",query+" illustrated Chinese wuxia scene background art"];
        const relevanceTerms=topic.toLowerCase().split(/[^a-z0-9]+/).filter(word=>word.length>=4&&!["chinese","wuxia","webtoon","illustrated","illustration","background","traditional","ancient","game","hand","drawn","manhua","comic","concept","environment","adult","with","from","under","across","into"].includes(word));
        const sceneScore=page=>{
          const title=(page.title||"").toLowerCase(),tags=(page.tags||"").toLowerCase(),combined=title+" "+tags;
          const styleScore=["wuxia","martial","chinese","illustration","drawing","artwork","manhua","webtoon","comic","concept art","game art","environment","hand drawn","painting"].reduce((n,w)=>n+(combined.includes(w)?7:0),0);
          const contextScore=relevanceTerms.reduce((n,word)=>n+(combined.includes(word)?18:0),0);
          const penalty=/photograph|photography|photo|photorealistic|3d|render|statue|sculpture|cosplay|logo|screenshot|stock photo/i.test(combined)?160:0;
          return styleScore+contextScore-penalty;
        };
        photo=await findOpenverseIllustration(sceneQueries,sceneScore,20);
        if(!photo){
          const params=new URLSearchParams({action:"query",generator:"search",gsrsearch:query+" wuxia manhua webtoon hand drawn game illustration -photograph -photorealistic -3D -render",gsrnamespace:"6",gsrlimit:"12",prop:"imageinfo",iiprop:"url|extmetadata",iiurlwidth:"1200",format:"json",origin:"*"});
          const response=await fetch("https://commons.wikimedia.org/w/api.php?"+params.toString(),{headers:{"Accept":"application/json"}});
          if(!response.ok) throw new Error("이미지 검색 응답 오류");
          const data=await response.json(), pages=Object.values(data.query?.pages||{});
          const candidates=pages.filter(page=>page.imageinfo?.[0]?.thumburl?.startsWith("https://upload.wikimedia.org/")&&page.imageinfo?.[0]?.descriptionurl?.startsWith("https://commons.wikimedia.org/")&&reusableCommonsLicense(page.imageinfo?.[0]?.extmetadata||{})&&Math.max(Number(page.imageinfo?.[0]?.width||0),Number(page.imageinfo?.[0]?.height||0))>=600);
          if(!candidates.length) throw new Error("관련 이미지를 찾지 못했습니다.");
          const chosen=candidates.sort((a,b)=>{
            const score=page=>{
              const title=(page.title||"").toLowerCase();
              const styleScore=["wuxia","martial","chinese","illustration","drawing","artwork","manhua","webtoon","comic","anime","woodblock","print","scroll","mural","hand drawn","game art"].reduce((n,w)=>n+(title.includes(w)?5:0),0);
              const contextScore=relevanceTerms.reduce((n,word)=>n+(title.includes(word)?16:0),0);
              const penalty=/photograph|photo|photorealistic|3d|render|statue|sculpture|cosplay|stock photo/i.test(title)?160:0;
              return styleScore+contextScore-penalty;
            };
            return score(b)-score(a);
          })[0];
          const info=chosen.imageinfo[0],meta=info.extmetadata||{},license=reusableCommonsLicense(meta);
          photo={src:info.thumburl,page:info.descriptionurl,title:chosen.title.replace(/^File:/,""),artist:(meta.Artist?.value||"").replace(/<[^>]*>/g,"").trim(),provider:"Wikimedia Commons",license:license.name,licenseUrl:license.url};
        }
        sceneImageCache.set(cacheKey,photo);
        storeSceneImage(cacheKey,photo);
      } else {
        sceneImageCache.set(cacheKey,photo);
      }
      if (requestId !== sceneImageRequest || !target.isConnected) return;
      const figure = document.createElement("figure");
      figure.className = "game-context-image";
      const img = document.createElement("img");
      img.src = photo.src; img.alt = panels[index][0]+" 관련 무협 장면 이미지"; img.loading = "lazy"; img.referrerPolicy = "no-referrer";
      // A catalogue thumbnail can expire or disappear after its metadata was cached.
      // Remove the optional figure rather than leaving a broken-image placeholder in the game UI.
      img.onerror = () => { figure.remove(); sceneImageCache.delete(cacheKey); try { window.localStorage.removeItem(cacheKey); } catch {} };
      const caption = document.createElement("figcaption");
      const link = document.createElement("a"); link.href = photo.page; link.target = "_blank"; link.rel = "noopener noreferrer"; link.textContent = "이미지 출처: "+photo.title;
      caption.append(link);
      if (photo.artist) caption.append(document.createTextNode(" · "+photo.artist));
      appendLicenseCredit(caption,photo);
      figure.append(img,caption);
      const sceneBody = target.querySelector(":scope > .panel-scene-content");
      (sceneBody || target).prepend(figure);
    } catch (error) {
      if (requestId !== sceneImageRequest) return;
      // Keep the player scene free of technical image-search notices.
    }
  }

  function displayGameValue(value) {
    if (typeof value !== "string") return String(value);
    value = value
      .replace(/\s*\(\s*(?:의뢰|퀘스트|물품|인물)?\s*ID\s*:\s*[0-9a-f]{8}-[0-9a-f-]{27,}\s*\)/gi, "")
      .replace(/\s*(?:의뢰|퀘스트|물품|인물)?\s*ID\s*:\s*[0-9a-f]{8}-[0-9a-f-]{27,}/gi, "")
      .replace(/\s{2,}/g, " ").trim();
    const labels = {
      campaign_initialization: "캐릭터 생성 및 시작 물품 지급",
      system_created: "시스템 생성",
      player_created: "주인공 생성",
      confirmed: "확인",
      unconfirmed: "미확인",
      unknown: "미확인",
      weapon: "무기",
      armor: "방어구",
      clothing: "의복",
      consumable: "소모품",
      held: "보유 중",
      owned: "소유 중",
      traveling: "이동 중",
      arrived: "도착",
      completed: "완료",
      pending: "대기 중"
    };
    return labels[value] || value;
  }

  function renderReadablePanel(value, rootKey = "") {
    playerDataContent.replaceChildren();
    playerDataContent.classList.add("readable-panel");
    playerDataContent.dataset.panelLayout = "panel-" + String(currentPanelIndex);
    // Preserve the semantic collection name at the root. Without this key,
    // character_codex is rendered as an anonymous array and portrait lookup is skipped.
    playerDataContent.append(renderReadableValue(value, rootKey));
  }

  // Presentation metadata only: existing read-model data and action handlers remain unchanged.
  const panelScenes = {
    1: ["CHARACTER · STATUS", "능력의 흐름", "주인공의 실제 능력치와 성장 수치를 살펴봅니다."],
    2: ["CHARACTER · CONDITION", "몸에 새겨진 흔적", "확인된 부상과 신체 상태, 회복 기록을 살펴봅니다."],
    3: ["MARTIAL ARTS · MANUAL", "무공 비급", "현재 보유한 심법과 무공, 초식 및 숙련 정보를 살펴봅니다."],
    4: ["EQUIPMENT · ARMORY", "병장과 장비", "실제로 소유하거나 보유 중인 장비와 취득 이력을 살펴봅니다."],
    5: ["INVENTORY · BELONGINGS", "행낭과 소지품", "현재 보유 물품과 수량, 무게 및 사용 조건을 살펴봅니다."],
    6: ["JIANGHU · PEOPLE", "강호 인물록", "확인된 인물과 공개된 신상 정보만 열람합니다."],
    7: ["MARTIAL ARTS · CODEX", "무공 도감", "직접 확인한 무공의 종류와 초식, 습득 정보를 살펴봅니다."],
    8: ["EQUIPMENT · CODEX", "기물 도감", "확인된 장비의 외형과 재료, 성능 및 획득 경위를 살펴봅니다."],
    9: ["JIANGHU · REGIONS", "산하 지리지", "방문하거나 확인한 지역의 지리와 공개 정보를 살펴봅니다."],
    10: ["JIANGHU · TIES", "은원과 인연", "플레이어가 실제로 맺은 은혜와 약속, 빚과 원한을 살펴봅니다."],
    11: ["COMBAT · CHRONICLE", "실전 기록", "참여한 전투의 행동과 판정, 피해 및 결과를 살펴봅니다."],
    12: ["JIANGHU · FACTIONS", "문파와 세력", "공개된 세력의 근거지와 구성, 역할 정보를 살펴봅니다."],
    13: ["JIANGHU · MISSIONS", "의뢰와 임무", "공개 의뢰와 현재 참여 중인 임무 및 결과를 살펴봅니다."],
    14: ["WORLD · RUMORS", "강호 동향", "현재 시각과 공개 소문, 확인된 세계 사건을 살펴봅니다."],
    15: ["FACE TO FACE · MESSAGES", "대화와 교류", "실제로 주고받았거나 전달받은 인물 간 대화·연락 기록을 살펴봅니다."],
    16: ["SAVE · ARCHIVE", "여정의 기록과 보존", "현재 기기의 저장본과 보관 원본을 확인하고 내보내거나 가져옵니다."],
    17: ["CULTIVATION · GROWTH", "수련과 돌파", "경지와 체질, 능력치 경험치 및 무공 수련 기록을 살펴봅니다."],
    18: ["MARKET · EXCHANGE", "강호의 장터", "실제 보유 화폐와 거래 기록, 확인 가능한 상점 정보를 살펴봅니다."],
    19: ["JOURNEY · ROUTES", "산천과 여로", "현재 위치와 확인된 목적지, 경로 및 이동 기록을 살펴봅니다."],
    20: ["REPUTATION · RENOWN", "명성과 악명", "실제로 발생한 명성·평판·범죄·현상금 기록을 살펴봅니다."],
    21: ["LIFE · DAILY RHYTHM", "시각과 일상", "주인공의 일정과 현재 세계 시각, 생활 기록을 살펴봅니다."],
    22: ["COMBAT · TACTICS", "대치와 전술", "진행 중인 전투와 확인된 상대 정보, 현재 행동 가능 상태를 살펴봅니다."],
    23: ["CRAFT · RESEARCH", "제작과 연구", "직접 수행하거나 목격한 제작·연구의 과정과 결과를 살펴봅니다."],
    24: ["SENSE · OBSERVATION", "관찰과 감정", "확인·추정·미확인으로 구분된 관찰 정보와 신뢰도를 살펴봅니다."],
    25: ["FATE · DISCOVERY", "기연과 비밀의 단서", "발견한 기연과 직접 확인한 단서 및 위험 기록을 살펴봅니다."],
    26: ["LETTERS · CORRESPONDENCE", "서신과 전갈", "실제로 발신하거나 전달받은 서신과 확인한 정보만 살펴봅니다."],
    27: ["CHRONICLE · LEGACY", "강호의 발자취", "플레이어와 관련된 사건 연대기 및 가족·가문 기록을 살펴봅니다."],
    28: ["JOURNAL · FIELD GUIDE", "강호 안내서", "각 분야의 기록 화면으로 이동하는 안내를 제공합니다."]
  };
  function applyPanelScene(index) {
    const scene = panelScenes[index];
    if (!scene) return;
    playerDataPanel.dataset.sceneIndex = String(index);
    playerDataPanel.classList.add("immersive-detail-panel");
    const body = document.createElement("div");
    body.className = "panel-scene-content";
    while (playerDataContent.firstChild) body.append(playerDataContent.firstChild);
    const header = document.createElement("header");
    header.className = "panel-scene-header";
    const kicker = document.createElement("p");
    kicker.className = "panel-scene-kicker";
    kicker.textContent = scene[0];
    const title = document.createElement("h3");
    title.className = "panel-scene-title";
    title.textContent = scene[1];
    const description = document.createElement("p");
    description.className = "panel-scene-description";
    description.textContent = scene[2];
    const meta = document.createElement("div");
    meta.className = "panel-scene-meta";
    const location = playerReadModel?.character_sheet?.identity?.location;
    const locationLabel = typeof location === "string" ? location : location?.label || location?.location_name || location?.location_id;
    const clock = playerReadModel?.dashboard?.world_clock?.datetime;
    [locationLabel, clock].filter(value => typeof value === "string" && value.trim()).forEach(value => {
      const chip = document.createElement("span");
      chip.textContent = value;
      meta.append(chip);
    });
    const back = document.createElement("button");
    back.type = "button";
    back.className = "panel-scene-back";
    back.textContent = "← 강호의 여정";
    back.addEventListener("click", () => getPanelButton(0)?.click());
    header.append(kicker, title, description, meta, back);
    playerDataContent.replaceChildren(header, body);
  }

  function populatePlayerRecoveryMeditationMethods() {
    if (!playerRecoveryMethod || !playerRecoveryMethodLabel) return;
    const activity = document.getElementById("player-recovery-activity")?.value;
    const martialArts = playerReadModel?.dashboard?.character?.martial_arts || [];
    const methods = martialArts.filter((art) =>
      art && typeof art.martial_art_id === "string"
      && typeof art.category === "string" && art.category.includes("심법")
    );
    const activeId = playerReadModel?.dashboard?.character?.meridians_dantian?.active_meditation_method_id || "";
    playerRecoveryMethod.replaceChildren();
    const standardOption = document.createElement("option");
    standardOption.value = "";
    standardOption.textContent = "기본 좌공 규칙";
    playerRecoveryMethod.append(standardOption);
    for (const method of methods) {
      const option = document.createElement("option");
      option.value = method.martial_art_id;
      option.textContent = method.name + (method.grade ? " · " + method.grade : "");
      playerRecoveryMethod.append(option);
    }
    playerRecoveryMethod.value = methods.some((method) => method.martial_art_id === activeId) ? activeId : "";
    playerRecoveryMethodLabel.hidden = activity !== "meditation" || methods.length === 0;
  }

  document.getElementById("player-recovery-activity")?.addEventListener("change", populatePlayerRecoveryMeditationMethods);

  function renderPlayerPanel(index) {
    if (!playerReadModel && index !== 16 && index !== 28) return;
    playerDataPanel.dataset.panelIndex = String(index);
    document.body.classList.toggle("game-dashboard-active", index === 0);
    playerDataPanel.classList.remove("immersive-detail-panel");
    delete playerDataPanel.dataset.sceneIndex;
    playerDataPanel.classList.toggle("game-dashboard-panel", index === 0);
    playerDataContent.classList.toggle("game-dashboard", index === 0);
    void renderContextImage(index);
    const entry = playerPanelData[index];
    if (advanceWorldTimeButton) advanceWorldTimeButton.disabled = false;
    if (playerGameEnded) {
      playerDataTitle.textContent = "플레이 종료";
      playerDataDescription.textContent = "이번 플레이는 종료되었습니다. 저장본 복원 없이 게임 진행은 재개되지 않습니다.";
      playerDataContent.textContent = "주인공 사망에 따라 플레이를 종료했습니다.";
      playerDeathControls.hidden = true;
      if (advanceWorldTimeButton) advanceWorldTimeButton.disabled = true;
      document.getElementById("quest-abandon-controls").hidden = true;
      [helpPanelControls, combatControls, trainingControls, playerRecoveryControls,
        playerTravelControls, playerOpportunityControls, questAcceptControls,
        questCompleteControls, questClaimControls, informationShareControls,
        currencyGiftControls, inventoryTransferControls, familyCreateControls, injuryControls].forEach(node => { if (node) node.hidden = true; });
      playerDataPanel.hidden = false;
      return;
    }
    playerDataTitle.textContent = panels[index][0];
    injuryControls.hidden = index !== 2;
    if (index === 2) populateInjuryTreatmentOptions();
    playerRecoveryControls.hidden = index !== 21;
    populatePlayerRecoveryMeditationMethods();
    playerTravelControls.hidden = index !== 19;
    if (index === 19) populatePlayerTravelDestinationOptions();
    playerOpportunityControls.hidden = index !== 25;
    questAcceptControls.hidden = index !== 13;
    questCompleteControls.hidden = index !== 13;
    document.getElementById("quest-abandon-controls").hidden = index !== 13;
    questClaimControls.hidden = index !== 13;
    informationShareControls.hidden = index !== 26;
    currencyGiftControls.hidden = index !== 18;
    inventoryTransferControls.hidden = index !== 5;
    if (index === 5) populateInventoryTransferOptions();
    populateKnownNpcOptions();
    populateQuestAndOpportunityOptions();
    populateCombatOptions();
    populateTrainingOptions();
    familyCreateControls.hidden = index !== 27;
    combatControls.hidden = index !== 22;
    trainingControls.hidden = index !== 17 && index !== 3;
    playerDeathControls.hidden = true;
    helpPanelControls.hidden = index !== 28;
    if (index === 26) populateInformationShareOptions();
    if (playerReadModel?.player_death?.is_dead) {
      playerDataTitle.textContent = "주인공 사망";
      playerDataDescription.textContent = "사망이 확정되었습니다. 자동 승계는 없으며, 플레이 종료 또는 사망 이전의 가장 최근 검증 저장본 복원을 선택해야 합니다.";
      renderReadablePanel(playerReadModel.player_death);
      [helpPanelControls, combatControls, trainingControls, playerRecoveryControls,
        playerTravelControls, playerOpportunityControls, questAcceptControls,
        questCompleteControls, questClaimControls, informationShareControls,
        currencyGiftControls, inventoryTransferControls, familyCreateControls].forEach(node => { if (node) node.hidden = true; });
      playerDeathControls.hidden = false;
      if (advanceWorldTimeButton) advanceWorldTimeButton.disabled = true;
      document.getElementById("quest-abandon-controls").hidden = true;
      playerDeathRestoreButton.disabled = playerDeathRestoreBusy;
      playerDataPanel.hidden = false;
      return;
    }
    if (index === 0) {
      title.textContent = "강호의 여정";
      description.textContent = "현재 위치와 주인공의 상태를 확인하고 강호의 다음 행보를 선택합니다.";
      breadcrumb.textContent = "강호의 여정";
      number.textContent = "강호의 여정";
      playerDataTitle.textContent = "현재 상황";
      playerDataPanel.hidden = false;
      renderGameDashboard();
      // Keep the approved free-narrative AI GM in the primary play surface.
      // The same existing bridge is reused; no new action or game rule is introduced.
      renderHelpPanel();
      const gmBridge = helpPanelLinks.querySelector("#gm-ai-bridge");
      if (gmBridge) playerDataContent.append(gmBridge);
      return;
    }
    if (index === 28) {
      playerDataTitle.textContent = panels[index][0];
      playerDataDescription.textContent = "전투·성장·무공·지도 분야별 바로가기를 제공합니다. 실제 기록과 규칙은 각 패널에서 확인합니다.";
      playerDataContent.textContent = "도움말은 화면 탐색만 수행하며 세계 시계, AP/MP, 화폐 및 아이템을 변경하지 않습니다.";
      playerDataPanel.hidden = false;
      renderHelpPanel();
      applyPanelScene(28);
      return;
    }
    if (index === 16) {
      playerDataTitle.textContent = panels[index][0];
      playerDataPanel.hidden = false;
      void renderSavePanel();
      return;
    }
    savePanelRequest += 1;
    if (!entry) {
      playerDataDescription.textContent = "이 패널의 읽기 데이터 연결은 아직 구현되지 않았습니다.";
      playerDataContent.textContent = "현재 로컬 엔진의 플레이어 읽기 모델에 해당 항목이 없습니다.";
    } else {
      const [path, description] = entry;
      const value = path.split(".").reduce((current, key) => current && current[key], playerReadModel);
      const displayedValue = index === 4 || index === 8
        ? { held_items: playerReadModel.inventory?.held || [], owned_elsewhere: playerReadModel.inventory?.owned_elsewhere || [], transfer_history: playerReadModel.inventory?.transfer_history || [], note: "장비 슬롯/장착 상태는 별도 정본 필드가 없어 추정하지 않습니다." }
        : index === 9
          ? { travel_records: playerReadModel.player_travel || [], route_destinations: value || [] }
        : index === 15
          ? { messages: value || [], known_information: playerReadModel.known_information || [] }
        : index === 21
          ? { player_schedule: value, world_clock: playerReadModel.dashboard.world_clock }
        : index === 24
          ? { opportunities: value || [], known_information: playerReadModel.known_information || [] }
        : index === 19
        ? {
            current_location: playerReadModel.character_sheet?.identity?.location || null,
            travel_records: playerReadModel.player_travel || [],
            available_destinations: playerReadModel.travel_destinations || [],
            directly_reachable_destinations: playerReadModel.direct_travel_destinations || []
          }
        : index === 13
        ? { available_quests: value, participation_journal: playerReadModel.quest_journal || [] }
        : index === 14
          ? {
              world_clock: playerReadModel.dashboard.world_clock,
              player_location: playerReadModel.character_sheet.identity.location,
              public_factions: playerReadModel.faction_codex || [],
              public_npc_profiles: playerReadModel.character_codex || [],
              public_rumors: value
            }
          : index === 26
          ? { known_information: value, messages: playerReadModel.messages || [] }
        : index === 27
          ? { chronicle: value, family_history: playerReadModel.family_history || [] }
          : index === 17
            ? { cultivation: playerReadModel.character_sheet.cultivation, growth: playerReadModel.character_sheet.growth, martial_arts: playerReadModel.character_sheet.martial_arts }
            : value;
      playerDataDescription.textContent = index === 4 || index === 8
        ? "현재 소유하거나 보유한 물품과 공개된 취득 이력만 표시합니다. 데이터에 장비 슬롯/장착 상태가 없으므로 착용 여부를 추정하지 않습니다."
        : index === 7
          ? "주인공이 실제 보유한 무공과 초식만 표시합니다. 미습득 무공이나 숨겨진 비급 내용은 생성하지 않습니다."
        : index === 9
          ? "현재 플레이어 이동 기록과 정본 경로 목적지 목록을 표시합니다. 방문하지 않은 장소의 비밀·상세 지형은 공개하지 않습니다."
        : index === 15
          ? "주인공이 발신했거나 실제 전달받은 서신과 본인이 확인한 정보만 표시합니다."
        : index === 21
          ? "주인공 자신의 일정만 표시합니다. NPC의 비공개 일정이나 내부 목표는 노출하지 않습니다."
        : index === 24
          ? "발견한 기연 기록과 주인공이 실제 확인한 정보만 표시합니다. 미발견 기연·보상·비밀은 노출하지 않습니다."
        : index === 6
        ? "정본 공개 명부의 이름·별호·소문상 경지·공개 소개만 표시합니다. 숨겨진 능력치·관계·일정은 표시하지 않습니다."
        : index === 10
          ? "플레이어 본인이 가진 방향성 관계 기록만 표시합니다. NPC가 주인공에 대해 숨긴 감정은 노출하지 않습니다."
          : index === 12
            ? "정본 공개 세력의 이름·유형·근거지·역할만 표시합니다. 비공개 전력·자산·내부 정보는 표시하지 않습니다."
            : index === 22
          ? "진행 중인 전투의 플레이어 행동권·자원·활성 방어와 이미 확인한 상대 정보만 표시합니다. 상대의 숨겨진 능력치·비밀 주사위는 노출하지 않습니다."
          : index === 13
        ? "공개 의뢰 게시판과 플레이어의 참여·보상 기록. 보상 템플릿과 NPC의 비공개 단서는 표시하지 않습니다."
        : index === 14
          ? "정본 세계 시각·주인공의 현재 위치·공개 인물/세력 명부·공개 소문만 표시합니다. NPC 비공개 이동과 세력 내부 동향은 노출하지 않습니다."
        : index === 26
          ? "플레이어가 확인한 정보와 본인에게 실제 발신·도착한 서신 이력. 미도착 서신과 타인의 서신은 표시하지 않습니다."
          : index === 27
          ? "플레이어 관련 사건 및 가족·가문 기록"
          : description;
      renderReadablePanel(displayedValue ?? null, index === 6 ? "character_codex" : "");
      applyPanelScene(index);
    }
    playerDataPanel.hidden = false;
    if (playerRecoveryResult && playerRecoveryStatusText) playerRecoveryResult.textContent = playerRecoveryStatusText;
  }

  const nav = document.getElementById("panel-navigation");
  const getPanelButton = (index) => nav.querySelector(`.panel-link[data-panel-index="${Number(index)}"]`);
  const title = document.getElementById("panel-title");
  const description = document.getElementById("panel-description");
  const number = document.getElementById("panel-number");
  const breadcrumb = document.getElementById("breadcrumb-current");
  const connection = document.querySelector(".connection-state");
  const accountStatus = document.getElementById("account-status");
  const loginButton = document.getElementById("kakao-login");
  const logoutButton = document.getElementById("kakao-logout");
  const backgroundSelect = document.getElementById("starting-background");
  const backgroundDetails = document.getElementById("starting-background-details");
  const campaignCreateCard = document.getElementById("campaign-create-card");
  const existingSaveChoice = document.getElementById("existing-save-choice");
  const existingSaveDescription = document.getElementById("existing-save-description");
  const existingSaveResult = document.getElementById("existing-save-result");
  const resumeExistingGameButton = document.getElementById("resume-existing-game");
  const startNewGameButton = document.getElementById("start-new-game");
  const campaignCreateForm = document.getElementById("campaign-create-form");
  const campaignCreateResult = document.getElementById("campaign-create-result");
  const campaignCreateSubmit = document.getElementById("campaign-create-submit");
  const campaignSaveImportButton = document.getElementById("campaign-save-import-button");
  const campaignSaveImportFile = document.getElementById("campaign-save-import-file");
  const campaignSaveImportResult = document.getElementById("campaign-save-import-result");
  const campaignSaveArchiveControls = document.getElementById("campaign-save-archive-controls");
  const campaignSaveArchiveSelect = document.getElementById("campaign-save-archive-select");
  const campaignSaveArchiveExportButton = document.getElementById("campaign-save-archive-export-button");
  const campaignSaveArchiveResult = document.getElementById("campaign-save-archive-result");
  const characterDraftControls = document.getElementById("character-draft-controls");
  const characterRerollField = document.getElementById("character-reroll-field");
  const characterRerollButton = document.getElementById("character-reroll-button");
  const characterConfirmButton = document.getElementById("character-confirm-button");
  const characterDraftStatus = document.getElementById("character-draft-status");
  let characterCreationDraft = null;
  let startingBackgrounds = [];
  function renderStartingBackground() {
    const selected = startingBackgrounds.find(item => item.background_id === backgroundSelect.value);
    if (!selected) return;
    backgroundDetails.textContent = [
      selected.label,
      `소속: ${selected.faction || "무소속"}`,
      `출신 권역: ${selected.region}`,
      `시작 위치: ${selected.location}`,
      `기본 무기: ${selected.weapon_name} (${selected.weapon_type}, ${selected.weapon_weight_kg}kg)`,
      `의복: ${selected.clothing_name} (${selected.clothing_weight_kg}kg)`,
      `기초 무학: ${selected.training_name}`,
      `시작 화폐: ${selected.currency_wen.toLocaleString("ko-KR")}문`,
      "공통 시작 경지: 삼류 초입 · 기본 경맥/단전 용량: 각 10 · 시작 MP: 90",
      "초식 피해·AP/MP 비용·체질/음양 효과는 임의로 부여하지 않음"
    ].join("\n");
  }
  let campaignArchiveExportPayload = null;
  let campaignArchiveExportRequest = 0;
  async function prepareCampaignArchiveExport() {
    const requestId = ++campaignArchiveExportRequest;
    const key = campaignSaveArchiveSelect.value;
    campaignArchiveExportPayload = null;
    if (!key) {
      campaignSaveArchiveExportButton.disabled = true;
      return;
    }
    campaignSaveArchiveExportButton.disabled = true;
    try {
      const contents = await window.localGameEngine.saveStore.readArchive(key);
      const archive = (await window.localGameEngine.saveStore.listArchives()).find(item => item.key === key);
      if (requestId !== campaignArchiveExportRequest || campaignSaveArchiveSelect.value !== key) return;
      if (typeof contents !== "string" || !contents) throw new Error("선택한 보관본을 찾을 수 없습니다.");
      const stamp = (archive?.archived_at || "backup").replace(/[:.]/g, "-");
      campaignArchiveExportPayload = { key, contents, stamp };
      campaignSaveArchiveResult.textContent = "선택한 보관본을 내보낼 준비가 되었습니다.";
    } catch (error) {
      if (requestId === campaignArchiveExportRequest) {
        campaignSaveArchiveResult.textContent = "보관본 준비 실패: " + error.message;
      }
    } finally {
      if (requestId === campaignArchiveExportRequest) campaignSaveArchiveExportButton.disabled = !campaignArchiveExportPayload;
    }
  }
  campaignSaveArchiveSelect.addEventListener("change", prepareCampaignArchiveExport);
  async function refreshCampaignSaveArchives() {
    try {
      const archives = await window.localGameEngine.saveStore.listArchives();
      campaignSaveArchiveSelect.replaceChildren();
      campaignArchiveExportPayload = null;
      if (!archives.length) {
        campaignSaveArchiveControls.hidden = true;
        campaignSaveArchiveExportButton.disabled = true;
        return;
      }
      for (const archive of archives) {
        const option = document.createElement("option");
        option.value = archive.key;
        const archivedAt = archive.archived_at ? new Date(archive.archived_at).toLocaleString("ko-KR") : "날짜 정보 없음";
        option.textContent = archivedAt + " · " + archive.size.toLocaleString("ko-KR") + "자";
        campaignSaveArchiveSelect.append(option);
      }
      campaignSaveArchiveControls.hidden = false;
      campaignSaveArchiveResult.textContent = archives.length + "개의 원본 보관본이 이 기기에 있습니다. 원본은 변경하지 않습니다.";
      await prepareCampaignArchiveExport();
    } catch (error) {
      campaignSaveArchiveControls.hidden = false;
      campaignSaveArchiveResult.textContent = "보관 목록을 불러오지 못했습니다: " + error.message;
    }
  }
  async function loadStartingBackgrounds() {
    try {
      const initialized = await waitForLocalEngine();
      await refreshCampaignSaveArchives();
      startingBackgrounds = initialized.starting_backgrounds || [];
      backgroundSelect.replaceChildren();
      const placeholder = document.createElement("option");
      placeholder.value = "";
      placeholder.textContent = "출신·배경을 직접 선택하세요";
      placeholder.disabled = true;
      placeholder.selected = true;
      backgroundSelect.append(placeholder);
      for (const item of startingBackgrounds) {
        const option = document.createElement("option");
        option.value = item.background_id;
        option.textContent = item.label;
        backgroundSelect.append(option);
      }
      if (characterCreationDraft) {
        backgroundSelect.value = characterCreationDraft.background_id;
        backgroundSelect.disabled = true;
      } else {
        backgroundSelect.value = "";
        backgroundSelect.disabled = false;
        backgroundSelect.required = true;
      }
      renderStartingBackground();
    } catch (error) {
      backgroundSelect.replaceChildren();
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "로컬 시작 배경을 불러오지 못했습니다.";
      backgroundSelect.append(option);
      backgroundDetails.textContent = error.message;
    }
  }
  backgroundSelect.addEventListener("change", renderStartingBackground);
  loadStartingBackgrounds();
  async function connectAccount() {
    try {
      const initialized = await waitForLocalEngine();
      const engine = window.localGameEngine;
      loginButton.hidden = true;
      logoutButton.hidden = true;
      const player = initialized.snapshot && initialized.snapshot.player;
      if (player) {
        const savedName = player.character_sheet?.identity?.name || player.dashboard?.character?.name || "저장된 캐릭터";
        existingSaveDescription.textContent = savedName + "의 저장 기록이 이 기기에 있습니다. 이어서 플레이하거나, 기존 기록을 별도 보관한 뒤 새 캐릭터를 만들 수 있습니다.";
        existingSaveChoice.hidden = false;
        document.getElementById("starting-background-card").hidden = true;
        campaignCreateCard.hidden = true;
        accountStatus.textContent = "저장된 캐릭터 확인 · 시작 방식을 선택하세요";
        return;
      }
      existingSaveChoice.hidden = true;
      document.getElementById("starting-background-card").hidden = false;
      campaignCreateCard.hidden = false;
      const draftPayload = await engine.previewCharacterCreationDraft();
      if (draftPayload && draftPayload.draft) {
        displayCharacterCreationDraft(draftPayload);
        accountStatus.textContent = "로컬 저장된 캐릭터 생성 초안 복원됨";
      } else {
        accountStatus.textContent = "새 로컬 캠페인 · 캐릭터 생성 대기";
      }
    } catch (error) {
      accountStatus.textContent = "로컬 게임 연결 실패: " + error.message;
      loginButton.hidden = true;
      logoutButton.hidden = true;
      campaignCreateCard.hidden = true;
    }
  }
  resumeExistingGameButton.addEventListener("click", async () => {
    resumeExistingGameButton.disabled = true;
    startNewGameButton.disabled = true;
    try {
      playerReadModel = await window.localGameEngine.readPlayerView();
      try { window.sessionStorage.removeItem("wuxia:auto-resume-after-character-confirm"); } catch {}
      existingSaveChoice.hidden = true;
      document.querySelector(".data-pending").hidden = true;
      document.body.classList.add("game-active");
      window.setGameMenuVisible?.(true);
      accountStatus.textContent = "저장된 캐릭터로 이어서 플레이 중";
      renderPlayerPanel(0);
    } catch (error) {
      existingSaveResult.textContent = "저장 기록을 불러오지 못했습니다: " + error.message;
      resumeExistingGameButton.disabled = false;
      startNewGameButton.disabled = false;
    }
  });
  startNewGameButton.addEventListener("click", async () => {
    resumeExistingGameButton.disabled = true;
    startNewGameButton.disabled = true;
    existingSaveResult.textContent = "기존 저장 기록을 보관하고 새 강호를 준비하고 있습니다...";
    try {
      await window.startNewLocalCampaign();
      resetGmAiSession();
      playerReadModel = null;
      characterCreationDraft = null;
      document.body.classList.remove("game-active");
      document.querySelector(".data-pending").hidden = false;
      existingSaveChoice.hidden = true;
      document.getElementById("starting-background-card").hidden = false;
      campaignCreateCard.hidden = false;
      characterDraftControls.hidden = true;
      campaignCreateSubmit.disabled = false;
      for (const input of campaignCreateForm.querySelectorAll("input")) input.disabled = false;
      campaignCreateForm.reset();
      backgroundSelect.disabled = false;
      backgroundSelect.value = "";
      await loadStartingBackgrounds();
      accountStatus.textContent = "새 캐릭터 생성 준비 완료 · 이전 저장 기록은 보관됨";
      existingSaveResult.textContent = "이전 저장 기록을 보관했습니다.";
    } catch (error) {
      existingSaveResult.textContent = "새 캐릭터 시작 실패: " + error.message;
      resumeExistingGameButton.disabled = false;
      startNewGameButton.disabled = false;
    }
  });
  campaignSaveImportButton.addEventListener("click", () => campaignSaveImportFile.click());
  campaignSaveImportFile.addEventListener("change", async () => {
    const file = campaignSaveImportFile.files && campaignSaveImportFile.files[0];
    if (!file) return;
    campaignSaveImportButton.disabled = true;
    campaignSaveImportResult.textContent = "세이브 파일의 형식·체크섬·정본 버전을 확인하고 있습니다...";
    try {
      const snapshot = await window.localGameEngine.importSave(await file.text());
      resetGmAiSession();
      playerGameEnded = false;
      if (snapshot.player) {
        playerReadModel = snapshot.player;
        document.body.classList.add("game-active");
        document.querySelector(".data-pending").hidden = true;
        window.setGameMenuVisible?.(true);
        campaignCreateCard.hidden = true;
        accountStatus.textContent = "외부 세이브 파일에서 플레이 상태 복원됨";
        renderPlayerPanel(0);
        campaignSaveImportResult.textContent = "세이브 파일을 검증하고 이 기기에 복원했습니다.";
      } else {
        campaignCreateCard.hidden = false;
        const draftPayload = await window.localGameEngine.previewCharacterCreationDraft();
        if (draftPayload && draftPayload.draft) displayCharacterCreationDraft(draftPayload);
        accountStatus.textContent = "세이브 파일에서 캐릭터 생성 초안 복원됨";
        campaignSaveImportResult.textContent = "캐릭터 생성 초안을 이 기기에 복원했습니다.";
      }
    } catch (error) {
      if (error.archiveKey) {
        await refreshCampaignSaveArchives();
        campaignSaveImportResult.textContent = "정본 규칙·세계 데이터 버전이 달라 복원하지 않았습니다. 기존 캠페인은 그대로 유지했고, 가져온 원본은 이 기기에 보관했습니다. 아래 보관본 내보내기로 백업할 수 있습니다.";
      } else {
        campaignSaveImportResult.textContent = "가져오기 실패: " + error.message;
      }
    } finally {
      campaignSaveImportButton.disabled = false;
      campaignSaveImportFile.value = "";
    }
  });
  campaignSaveArchiveExportButton.addEventListener("click", () => {
    const payload = campaignArchiveExportPayload;
    if (!payload || payload.key !== campaignSaveArchiveSelect.value) return;
    const blob = new Blob([payload.contents], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "wuxia-rpg-archived-save-" + payload.stamp + ".json";
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    campaignSaveArchiveResult.textContent = "보관된 세이브 원본을 그대로 내보냈습니다. 정본 버전이 달라 현재 게임에 바로 복원되지는 않습니다.";
  });

  campaignCreateForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!campaignCreateForm.reportValidity()) return;
    if (!backgroundSelect.value) { campaignCreateResult.textContent = "시작 배경을 먼저 선택해 주세요."; return; }
    const values = new FormData(campaignCreateForm);
    const payload = {
      background_id: backgroundSelect.value,
      name: String(values.get("name")).trim(),
      age: Number(values.get("age")),
      gender: String(values.get("gender")).trim()
    };
    campaignCreateSubmit.disabled = true;
    campaignCreateResult.textContent = "브라우저 로컬 엔진에서 캐릭터 생성 초안을 만드는 중...";
    try {
      const initialized = await waitForLocalEngine();
      await window.localGameEngine.createDraft({ ...payload, expected_world_tick: initialized.snapshot.state.world_tick_shijin });
      const result = await window.localGameEngine.previewCharacterCreationDraft();
      displayCharacterCreationDraft(result);
      campaignCreateResult.textContent = "캐릭터 생성 초안을 이 기기의 브라우저 저장소에 저장했습니다. 판정 결과를 확인하고 최대 2개 항목까지 재굴림할 수 있습니다.";
    } catch (error) {
      campaignCreateResult.textContent = "캐릭터 생성 실패: " + error.message;
    } finally {
      campaignCreateSubmit.disabled = Boolean(characterCreationDraft);
    }
  });
  injuryTreatmentTarget.addEventListener("change", populateSelectedInjuryConditions);

  injuryConditionForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!injuryConditionForm.reportValidity() || !playerReadModel) return;
    const submit = injuryConditionForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("injury_record_condition", { injury_id: injuryTreatmentTarget.value, condition: injuryTreatmentCondition.value, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; populateInjuryTreatmentOptions(); renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "치료 조건 기록 완료: " + injuryTreatmentCondition.value + ". 부상은 아직 치료 중이 아닙니다.";
    } catch (error) { injuryActionResult.textContent = "치료 조건 기록 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  injuryBeginTreatmentForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!injuryBeginTreatmentForm.reportValidity() || !playerReadModel) return;
    const submit = injuryBeginTreatmentForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("injury_begin_treatment", { injury_id: injuryBeginTarget.value, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; populateInjuryTreatmentOptions(); renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "치료가 시작되었습니다. 실제 회복량과 기간은 별도 정본 판정이 필요합니다.";
    } catch (error) { injuryActionResult.textContent = "치료 시작 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  injuryItemTarget.addEventListener("change", populateTreatmentItemOptions);
  injuryItemCondition.addEventListener("change", populateTreatmentItemOptions);

  injuryUseItemForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!injuryUseItemForm.reportValidity() || !playerReadModel) return;
    const submit = injuryUseItemForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("injury_use_item", { injury_id: injuryItemTarget.value, condition: injuryItemCondition.value, item_id: injuryItemId.value, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; populateInjuryTreatmentOptions(); renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "약재 1개를 소비하고 의료 NPC가 수행한 치료 조건을 사건으로 기록했습니다.";
    } catch (error) { injuryActionResult.textContent = "약재 사용 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  injuryCompleteTreatmentForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!injuryCompleteTreatmentForm.reportValidity() || !playerReadModel) return;
    const submit = injuryCompleteTreatmentForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("injury_complete_treatment", { injury_id: injuryCompleteTarget.value, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; populateInjuryTreatmentOptions(); renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "치료 완료 판정이 기록되었습니다. HP 회복이나 후유증 제거는 별도 효과로 자동 처리하지 않습니다.";
    } catch (error) { injuryActionResult.textContent = "치료 완료 실패: " + error.message; }
    finally { submit.disabled = false; }
  });
  familyCreateForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!familyCreateForm.reportValidity() || !playerReadModel) return;
    const familyName = document.getElementById("family-create-name").value.trim();
    const submit = familyCreateForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("create_family", { name: familyName, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; renderPlayerPanel(currentPanelIndex);
      familyCreateResult.textContent = result.name + " 가문 창설 완료 · 창설자 겸 초대 가주"; familyCreateForm.reset();
    } catch (error) { familyCreateResult.textContent = "가문 창설 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  currencyGiftForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!currencyGiftForm.reportValidity() || !playerReadModel) return;
    const recipientId = document.getElementById("currency-gift-recipient").value;
    const amountWen = Number(document.getElementById("currency-gift-amount").value);
    const submit = currencyGiftForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("gift_currency", { recipient_id: recipientId, amount_wen: amountWen, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; renderPlayerPanel(currentPanelIndex);
      currencyGiftResult.textContent = amountWen.toLocaleString("ko-KR") + "문 증여 완료 · 현재 잔액 " + playerReadModel.economy.balance_wen.toLocaleString("ko-KR") + "문";
      currencyGiftForm.reset();
    } catch (error) { currencyGiftResult.textContent = "증여 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  inventoryTransferForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!inventoryTransferForm.reportValidity() || !playerReadModel) return;
    const itemId = inventoryTransferItem.value;
    const recipientId = document.getElementById("inventory-transfer-recipient").value;
    if (!itemId) { inventoryTransferResult.textContent = "증여 가능한 물품이 없습니다."; return; }
    const submit = inventoryTransferForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("transfer_item", { item_id: itemId, recipient_id: recipientId, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; renderPlayerPanel(currentPanelIndex);
      inventoryTransferResult.textContent = result.item.name + " " + result.item.quantity + "개 전체 증여 완료 · 받는 인물 " + nearbyNpcName(recipientId);
      inventoryTransferForm.reset(); populateInventoryTransferOptions();
    } catch (error) { inventoryTransferResult.textContent = "물품 증여 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  informationShareForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!informationShareForm.reportValidity() || !playerReadModel) return;
    const recipientId = document.getElementById("information-share-recipient").value;
    const sourceInformationId = document.getElementById("information-share-source").value;
    if (!sourceInformationId) { informationShareResult.textContent = "전달할 확인 정보가 없습니다."; return; }
    const submit = informationShareForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      await window.localGameEngine.runAction("share_information", { recipient_id: recipientId, source_information_id: sourceInformationId, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = await window.localGameEngine.readPlayerView(); renderPlayerPanel(currentPanelIndex);
      informationShareResult.textContent = "정보 전달 완료 · 전달 방식: 정확 전달 · 상대의 믿음 여부는 미판정";
      informationShareForm.reset();
    } catch (error) { informationShareResult.textContent = "정보 전달 실패: " + error.message; }
    finally { submit.disabled = false; }
  });
  questAcceptForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!questAcceptForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-accept-id").value.trim();
    const submit = questAcceptForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("accept_quest", { quest_id: questId, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; renderPlayerPanel(currentPanelIndex);
      questAcceptResult.textContent = "선택한 의뢰 수락 완료 · 이 기기에 자동 저장"; questAcceptForm.reset();
    } catch (error) { questAcceptResult.textContent = "퀘스트 수락 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  questCompleteForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!questCompleteForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-complete-id").value.trim();
    const submit = questCompleteForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("complete_quest", { quest_id: questId, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; renderPlayerPanel(currentPanelIndex);
      questCompleteResult.textContent = result.quest_status === "완료" ? "선택한 의뢰 완료 · 전체 참여자 종결 확인" : "선택한 의뢰의 내 참여 완료 · 다른 참여자의 진행은 유지";
      questCompleteForm.reset();
    } catch (error) { questCompleteResult.textContent = "완료 판정 보류: " + error.message; }
    finally { submit.disabled = false; }
  });

  questAbandonForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!questAbandonForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-abandon-id").value.trim();
    const submit = questAbandonForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      await window.localGameEngine.runAction("abandon_quest", { quest_id: questId, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = await window.localGameEngine.readPlayerView(); renderPlayerPanel(currentPanelIndex);
      questAbandonResult.textContent = "선택한 의뢰 포기 완료 · 선점 상태는 정본 규칙에 따라 해제"; questAbandonForm.reset();
    } catch (error) { questAbandonResult.textContent = "퀘스트 포기 실패: " + error.message; }
    finally { submit.disabled = false; }
  });

  questClaimForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!questClaimForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-claim-id").value.trim();
    const submit = questClaimForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("claim_quest_item_reward", { quest_id: questId, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
      playerReadModel = result.player; renderPlayerPanel(currentPanelIndex);
      const claimedItems = Array.isArray(result.items) ? result.items : (result.item ? [result.item] : []);
      const claims = Array.isArray(result.claims) ? result.claims : (result.claim ? [result.claim] : []);
      const zeroShareCount = claims.filter(claim => claim.quantity === 0).length;
      if (claimedItems.length) {
        const itemSummary = claimedItems.map(item => item.name + " " + item.quantity + "개").join(", ");
        questClaimResult.textContent = "보상 수령 완료: " + itemSummary + " · 현재 위치에 귀속" + (zeroShareCount ? " · 배분 0개 기록 " + zeroShareCount + "건" : "");
      } else questClaimResult.textContent = "모든 보상 배분 결과 수량 0개 · 중복 수령 방지 기록 완료";
      questClaimForm.reset();
    } catch (error) { questClaimResult.textContent = "보상 수령 실패: " + error.message; }
    finally { submit.disabled = false; }
  });
  refreshPlayerViewButton.addEventListener("click", async () => {
    refreshPlayerViewButton.disabled = true;
    worldTimeActionResult.textContent = "이 기기의 로컬 게임 상태를 조회하고 있습니다...";
    try {
      playerReadModel = await window.localGameEngine.readPlayerView();
      worldTimeActionResult.textContent = "로컬 플레이 상태를 새로 불러왔습니다. 현재: " + playerReadModel.dashboard.world_clock.datetime;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) { worldTimeActionResult.textContent = "새로고침 실패: " + error.message; }
    finally { refreshPlayerViewButton.disabled = false; }
  });
  advanceWorldTimeButton.addEventListener("click", async () => {
    if (!playerReadModel) return;
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    advanceWorldTimeButton.disabled = true;
    worldTimeActionResult.textContent = "로컬 정본 세계 시계와 NPC 일정을 처리하고 있습니다...";
    try {
      const result = await window.localGameEngine.advanceTime(1, expectedWorldTick);
      playerReadModel = result.player;
      worldTimeActionResult.textContent = "세계 시계가 1시진 진행되었습니다. 현재: " + playerReadModel.dashboard.world_clock.datetime;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) { worldTimeActionResult.textContent = "시간 진행 실패: " + error.message; }
    finally { advanceWorldTimeButton.disabled = false; }
  });
  playerRecoveryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!playerRecoveryForm.reportValidity() || !playerReadModel) return;
    const activity = document.getElementById("player-recovery-activity").value;
    const elapsedShijin = Number(document.getElementById("player-recovery-duration").value);
    const meditationMethodId = playerRecoveryMethod?.value || null;
    const submit = playerRecoveryForm.querySelector("button[type='submit']");
    submit.disabled = true; playerRecoveryStatusText = "로컬 세계 시계·NPC 일정·회복을 처리하고 있습니다..."; playerRecoveryResult.textContent = playerRecoveryStatusText;
    try {
      const result = await window.localGameEngine.runAction("recover", {
        activity,
        elapsed_shijin: elapsedShijin,
        meditation_method_id: activity === "meditation" ? meditationMethodId : null,
        expected_world_tick: playerReadModel.dashboard.world_clock.tick,
      });
      playerReadModel = result.player;
      const labels = { rest: "일반 휴식", sleep: "수면", meditation: "집중 좌공" };
      const character = playerReadModel.dashboard.character;
      renderPlayerPanel(currentPanelIndex);
      playerRecoveryStatusText = labels[result.activity] + " " + result.elapsed_shijin + "시진 완료 · HP " + character.hp + "/" + character.max_hp + " · MP " + character.mp + "/" + character.max_mp + " · " + playerReadModel.dashboard.world_clock.datetime;
      playerRecoveryResult.textContent = playerRecoveryStatusText;
    } catch (error) { playerRecoveryStatusText = "활동 실패: " + error.message; playerRecoveryResult.textContent = playerRecoveryStatusText; }
    finally { submit.disabled = false; }
  });
  playerDeathEndButton.addEventListener("click", () => {
    playerGameEnded = true;
    renderPlayerPanel(currentPanelIndex);
  });

  playerDeathRestoreButton.addEventListener("click", () => {
    if (!playerReadModel?.player_death?.is_dead || playerDeathRestoreBusy) return;
    const fileInput = document.createElement("input");
    fileInput.type = "file"; fileInput.accept = "application/json,.json"; fileInput.hidden = true;
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files && fileInput.files[0]; if (!file) return;
      playerDeathRestoreBusy = true; playerDeathRestoreButton.disabled = true;
      playerDeathResult.textContent = "선택한 이전 세이브 파일의 형식과 정본 버전을 확인하고 있습니다...";
      try {
        const snapshot = await window.localGameEngine.importSave(await file.text());
        resetGmAiSession();
        playerReadModel = snapshot.player;
        playerGameEnded = Boolean(playerReadModel?.player_death?.is_dead);
        playerDeathResult.textContent = playerGameEnded ? "가져온 저장본도 사망 상태입니다. 다른 이전 세이브 파일을 선택해 주세요." : "이전 세이브 파일을 복원했습니다. 외부 검증 상태는 미검증입니다.";
        renderPlayerPanel(currentPanelIndex);
      } catch (error) { playerDeathResult.textContent = "복원할 수 없습니다: " + error.message; }
      finally { playerDeathRestoreBusy = false; playerDeathRestoreButton.disabled = false; fileInput.remove(); }
    });
    document.body.append(fileInput); fileInput.click();
  });
  function wireCombatForm(formId, action, resultLabel) {
    const form = document.getElementById(formId); if (!form) return;
    form.addEventListener("submit", async (event) => {
      event.preventDefault(); if (!playerReadModel || !form.reportValidity()) return;
      const values = Object.fromEntries(new FormData(form).entries());
      const payload = { ...values, expected_world_tick: playerReadModel.dashboard.world_clock.tick };
      if (formId === "combat-start-form") {
        const opponentIds = [...document.getElementById("combat-start-opponents").selectedOptions].map(option => option.value);
        if (opponentIds.length) payload.opponent_ids = opponentIds; else delete payload.opponent_ids;
      }
      if (formId === "combat-response-form") {
        for (const field of ["martial_art_id", "technique_id", "counter_martial_art_id", "counter_technique_id"]) if (!String(payload[field] || "").trim()) delete payload[field];
      }
      const submit = form.querySelector("button[type='submit']");
      const resultNode = document.getElementById("combat-action-result"); submit.disabled = true;
      resultNode.textContent = resultLabel + " 처리 중... 로컬 정본 엔진에서 전투 규칙과 자원을 검증합니다.";
      try {
        const result = await window.localGameEngine.runAction(action, payload);
        playerReadModel = result.player;
        resultNode.textContent = resultLabel + " 완료. 전투 기록과 대기 응답을 갱신했습니다.";
        renderPlayerPanel(currentPanelIndex);
      } catch (error) { resultNode.textContent = resultLabel + " 실패: " + error.message; }
      finally { submit.disabled = false; }
    });
  }

  wireCombatForm("combat-start-form", "combat_start", "전투 시작");
  wireCombatForm("combat-attack-form", "combat_attack", "플레이어 공격");
  wireCombatForm("combat-defense-form", "combat_activate_defense", "능동 방어");
  wireCombatForm("combat-passive-defense-form", "combat_activate_passive_defense", "수동 방어");
  wireCombatForm("combat-npc-turn-form", "combat_npc_turn", "NPC 행동");
  wireCombatForm("combat-retreat-form", "combat_retreat", "후퇴 시도");
  wireCombatForm("combat-response-form", "combat_respond", "피격 응답");
  wireCombatForm("combat-status-recovery-form", "combat_recover_status", "상태 회복");
  const trainingForm = document.getElementById("training-form");
  trainingForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!playerReadModel || !trainingForm.reportValidity()) return;
    const values = Object.fromEntries(new FormData(trainingForm).entries());
    const payload = { ...values, elapsed_shijin: Number(values.elapsed_shijin), expected_world_tick: playerReadModel.dashboard.world_clock.tick };
    const resultNode = document.getElementById("training-action-result");
    if (values.training_type !== "technique") delete payload.technique_id;
    if (values.training_type === "technique" && !payload.technique_id) { resultNode.textContent = "수련할 초식을 선택하세요."; return; }
    if (!payload.technique_id) delete payload.technique_id;
    const submit = trainingForm.querySelector("button[type='submit']"); submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction("train", payload);
      playerReadModel = result.player; resultNode.textContent = result.elapsed_shijin + "시진 수련을 마쳤습니다. XP와 판정 기록은 수련 사건에서 확인하세요.";
      renderPlayerPanel(currentPanelIndex);
    } catch (error) { resultNode.textContent = "수련 실패: " + error.message; }
    finally { submit.disabled = false; }
  });
  playerOpportunityForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!playerReadModel || !playerOpportunityForm.reportValidity()) return;
    const submit = event.submitter || playerOpportunityForm.querySelector("button[type='submit']");
    const action = submit.value === "acquire" ? "opportunity_acquire" : "opportunity_discover";
    submit.disabled = true;
    try {
      const result = await window.localGameEngine.runAction(action, {
        opportunity_id: String(new FormData(playerOpportunityForm).get("opportunity_id")).trim(),
        quest_id: String(new FormData(playerOpportunityForm).get("quest_id") || "").trim() || null,
        expected_world_tick: playerReadModel.dashboard.world_clock.tick
      });
      playerReadModel = result.player;
      playerOpportunityResult.textContent = action === "opportunity_acquire" ? "기연을 획득하고 정본 보상을 인벤토리에 기록했습니다." : "현장 발견을 기록했습니다. 획득은 별도 행동입니다.";
      renderPlayerPanel(currentPanelIndex);
    } catch (error) { playerOpportunityResult.textContent = "발견 실패: " + error.message; }
    finally { submit.disabled = false; }
  });
  async function submitPlayerTravel(action, payload, resultMessage) {
    const result = await window.localGameEngine.runAction(action, payload);
    playerReadModel = result.player;
    playerTravelResult.textContent = resultMessage;
    renderPlayerPanel(currentPanelIndex);
  }
  playerTravelForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!playerReadModel || !playerTravelForm.reportValidity()) return;
    const submit = playerTravelForm.querySelector("button[type='submit']");
    submit.disabled = true;
    playerTravelResult.textContent = "정본 경로와 소지 중량을 확인하고 이동을 시작합니다...";
    try {
      await submitPlayerTravel("travel_start", {
        destination_location_id: String(new FormData(playerTravelForm).get("destination_location_id")).trim(),
        quest_id: String(new FormData(playerTravelForm).get("quest_id") || "").trim() || null,
        expected_world_tick: playerReadModel.dashboard.world_clock.tick
      }, "이동을 시작했습니다. 세계 시계가 진행되면 현재 위치가 갱신됩니다.");
    } catch (error) {
      playerTravelResult.textContent = `이동 시작 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  playerTravelStop.addEventListener("click", async () => {
    if (!playerReadModel) return;
    playerTravelStop.disabled = true;
    playerTravelResult.textContent = "현재 위치에서 이동을 중단합니다...";
    try {
      await submitPlayerTravel("travel_stop", {
        expected_world_tick: playerReadModel.dashboard.world_clock.tick
      }, "현재 위치에서 이동을 중단했습니다.");
    } catch (error) {
      playerTravelResult.textContent = `이동 중단 실패: ${error.message}`;
    } finally {
      playerTravelStop.disabled = false;
    }
  });

  const pendingTitle = document.querySelector(".data-pending h3");
  const pendingText = document.querySelector(".data-pending p");
  const pendingFootnote = document.querySelector(".pending-footnote");

  const panelGroups = [
    { title: "주인공", indexes: [0,1,2,3,4,5] },
    { title: "도감", indexes: [6,7,8,9,10,12] },
    { title: "전투와 임무", indexes: [11,13,22] },
    { title: "강호와 인연", indexes: [14,15,20,26,27] },
    { title: "성장과 생활", indexes: [17,18,21,23,24,25] },
    { title: "탐험과 기록", indexes: [19,16,28] }
  ];
  panels.forEach(([name, detail], index) => {
    const group = panelGroups.find(item => item.indexes.includes(index));
    let section = nav.querySelector(`[data-panel-group="${group.title}"]`);
    if (!section) {
      section = document.createElement("section");
      section.className = "panel-group";
      section.dataset.panelGroup = group.title;
      const heading = document.createElement("h3");
      heading.className = "panel-group-title";
      heading.textContent = group.title;
      section.append(heading);
      nav.append(section);
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "panel-link";
    button.textContent = name;
    button.dataset.panelIndex = String(index);
    button.setAttribute("aria-pressed", index === 0 ? "true" : "false");
    button.addEventListener("click", () => {
      const marketTool = document.getElementById("market-quote-tool");
      marketTool.hidden = index !== 18;
      currentPanelIndex = index;
      nav.querySelectorAll(".panel-link").forEach(item => item.setAttribute("aria-pressed", item === button ? "true" : "false"));
      title.textContent = name;
      description.textContent = detail;
      breadcrumb.textContent = name;
      number.textContent = `PANEL ${String(index + 1).padStart(2, "0")} / ${panels.length}`;
      if (playerReadModel || index === 16 || index === 28) renderPlayerPanel(index);
      else playerDataPanel.hidden = true;
      // Selecting a panel on a narrow screen must dismiss the fixed navigation drawer.
      // Otherwise the drawer continues to cover the selected panel and intercepts clicks.
      if (window.matchMedia("(max-width: 760px)").matches && gameSidebar && workspace && menuToggle) {
        gameSidebar.hidden = true;
        workspace.classList.add("menu-collapsed");
        menuToggle.setAttribute("aria-expanded", "false");
        menuToggle.setAttribute("aria-label", "게임 메뉴 열기");
        menuToggle.textContent = "☰ 메뉴 열기";
      }
    });
    section.append(button);
  });
  description.textContent = panels[0][1];
  if (aiGmShortcut) {
    aiGmShortcut.addEventListener("click", () => {
      const homeButton = nav.querySelector('.panel-link[data-panel-index="0"]');
      if (homeButton) homeButton.click();
      document.body.classList.add("npc-dialogue-mode");
      if (gameSidebar && workspace && menuToggle) {
        gameSidebar.hidden = true;
        workspace.classList.add("menu-collapsed");
        menuToggle.setAttribute("aria-expanded", "false");
        menuToggle.setAttribute("aria-label", "게임 메뉴 열기");
        menuToggle.textContent = "☰ 메뉴 열기";
      }
      const gmPanel = document.querySelector('[aria-label="자유 서술 및 NPC 대화 AI GM"]');
      if (gmPanel) {
        gmPanel.scrollIntoView({ behavior: "smooth", block: "start" });
        const status = gmPanel.querySelector(".gm-ai-status");
        if (status && window.WuxiaGmAI && typeof window.WuxiaGmAI.prepare === "function") {
          status.textContent = "AI GM 연결을 확인하고 모델 준비를 시작합니다...";
          window.WuxiaGmAI.prepare().then(result => {
            status.textContent = result.provider === "cloudflare"
              ? "Cloudflare 무료 AI 연결이 준비되었습니다. 별도 모델 다운로드는 필요하지 않습니다."
              : "기기 내 AI 모델 다운로드 및 준비가 완료되었습니다. 이제 AI GM에게 말할 수 있습니다.";
          }).catch(error => {
            status.textContent = "AI GM 준비 실패: " + error.message;
          });
        }
      }
    });
  }

  async function connectApi() {
    try {
      const initialized = await waitForLocalEngine();
      const start = initialized.start;
      connection.textContent = "브라우저 로컬 엔진 연결";
      if (initialized.saveRecovery?.archived) {
        pendingTitle.textContent = "기존 저장본을 안전하게 보관했습니다";
        pendingText.textContent = "이전 저장본은 정본 규칙·세계 데이터 버전이 달라 자동으로 불러오지 않았습니다. 기존 기록은 이 기기의 보관 영역에 남겨 두었고, 현재 정본으로 새 시작 상태를 준비했습니다. 캐릭터 생성부터 진행해 주세요.";
        pendingFootnote.textContent = "기존 저장본은 삭제하지 않았습니다. 캐릭터 생성 화면의 보관본 내보내기 또는 게임 내 저장 관리 메뉴에서 원본 JSON을 백업할 수 있습니다.";
      } else {
        pendingTitle.textContent = "로컬 캠페인 시작 준비";
        pendingText.textContent = "정본 시작 시점은 " + start.gregorian.replace("T", " ") + " (" + start.shijin + "), " + start.dynasty + " " + start.emperor + " · " + start.reign + "입니다. 게임 상태와 저장은 이 기기에서 처리됩니다.";
        pendingFootnote.textContent = "플레이 중에만 세계 시간이 진행됩니다. 같은 기기는 브라우저 저장을 사용하고, 다른 기기로 옮길 때는 세이브 파일을 사용합니다. 서버 계정이나 클라우드 동기화는 사용하지 않습니다.";
      }
    } catch (error) {
      connection.textContent = "로컬 게임 엔진 초기화 실패";
      pendingTitle.textContent = "게임 엔진을 시작하지 못했습니다.";
      pendingText.textContent = error.message;
      pendingFootnote.textContent = "정적 게임 파일과 브라우저 호환성을 확인해야 합니다.";
    }
  }
  const marketForm = document.getElementById("market-quote-form");
  const marketResult = document.getElementById("market-quote-result");

  marketForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!marketForm.reportValidity()) return;
    const values = new FormData(marketForm);
    const payload = { base_price_wen: Number(values.get("base_price_wen")), supply_index: Number(values.get("supply_index")), demand_index: Number(values.get("demand_index")), regional_price_index_percent: Number(values.get("regional_price_index_percent")) };
    marketResult.textContent = "로컬 참고 시세 계산 중...";
    try { marketResult.textContent = JSON.stringify(await window.localGameEngine.marketQuote(payload), null, 2); }
    catch (error) { marketResult.textContent = "시세 계산 실패: " + error.message; }
  });
  const barterForm = document.getElementById("barter-compare-form");
  const barterResult = document.getElementById("barter-compare-result");

  barterForm.addEventListener("submit", async (event) => {
    event.preventDefault(); if (!barterForm.reportValidity()) return;
    const values = new FormData(barterForm);
    const parseValues = raw => { const parts = String(raw).split(",").map(part => part.trim()); if (parts.some(part => !/^[1-9][0-9]*$/.test(part))) return null; return parts.map(Number); };
    const offered = parseValues(values.get("offered_values")); const requested = parseValues(values.get("requested_values"));
    if (!offered || !requested) { barterResult.textContent = "각 물품 가치는 1 이상의 정수로 입력하고 쉼표로 구분해 주세요."; return; }
    barterResult.textContent = "로컬 물물교환 가치 비교 중...";
    try { barterResult.textContent = JSON.stringify(await window.localGameEngine.barterCompare({ offered_values_wen: offered, requested_values_wen: requested }), null, 2); }
    catch (error) { barterResult.textContent = "비교 실패: " + error.message; }
  });
  const previewForm = document.getElementById("character-roll-preview-form");
  const previewResult = document.getElementById("character-roll-preview-result");
  const weaponAffinityTypes = ["검", "도", "창", "극·월아", "봉", "쌍검", "비수·단도", "암기", "활·궁", "편·연병기", "부채·철선", "선장·석장"];
  const renderCharacterPreview = (result, isDraft = false) => {
    const statLabels = {
      STR: "근력", AGI: "민첩", STA: "체력", DUR: "내구", SENSE: "감각"
    };
    const lines = [
      isDraft ? "캐릭터 생성 초안 · 이 기기 저장소 저장됨" : "캐릭터 생성 미리보기 · 저장되지 않음",
      `재능: ${result.talent.grade} (D100 ${result.talent.roll})`,
      `심법 동시 보유 한도: ${result.talent.simultaneous_meditation_method_limit}개`,
      "",
      "능력치 주사위 적용 방식",
      "각 능력치의 D100 결과가 그대로 해당 능력치의 초기 수치가 됩니다. 확정하면 이 수치가 실제 캐릭터에 저장되어 전투·행동·성장 판정의 기초값으로 사용됩니다.",
      "",
      "핵심 능력치 · 주사위 결과 → 실제 초기 수치"
    ];
    Object.entries(result.core_stats).forEach(([key, value]) => {
      lines.push(`- ${statLabels[key] || key}: D100 ${value.roll} → 초기 수치 ${value.value}`);
    });
    if (result.background) {
      lines.push("", `시작 배경: ${result.background.label}`, `출신/시작 위치: ${result.background.origin} · ${result.background.starting_location}`);
    }
    const affinityRows = result.weapon_affinities || (result.weapon_affinity ? [result.weapon_affinity] : []);
    if (affinityRows.length) {
      lines.push("", "무기 계통별 적성 · 각 계통 독립 D100");
      affinityRows.forEach(item => {
        const modifier = item.modifier || {};
        const hit = Number(modifier.hit_bonus_percentage_points || 0);
        const damage = Number(modifier.damage_bonus_percent || 0);
        lines.push(`- ${item.weapon_type}: ${item.grade} (D100 ${item.roll}) · 명중 ${hit >= 0 ? "+" : ""}${hit}%p · 피해 ${damage >= 0 ? "+" : ""}${damage}%`);
      });
      lines.push("적용 효과: 실제 사용하는 무기 계통과 일치하는 적성만 해당 공격에 적용됩니다.");
    }
    if (result.constitution_rarity) {
      lines.push(
        "",
        `체질 희귀도: ${result.constitution_rarity.rarity} (D1000 ${result.constitution_rarity.roll})`,
        `세부 체질: ${result.constitution_rarity.subtype} · 속성 ${result.constitution_rarity.attribute}`,
        `효과: ${result.constitution_rarity.mechanical_effect}`,
        "적용 효과: 체질 속성과 무공의 음양 속성 궁합 판정에 사용됩니다."
      );
    }
    if (result.yin_yang_tendency) {
      lines.push(
        `음양 성향: ${result.yin_yang_tendency.type} · ${result.yin_yang_tendency.rarity} (D100 ${result.yin_yang_tendency.roll})`,
        `효과: ${result.yin_yang_tendency.mechanical_effect}`,
        "적용 효과: 무공의 음양 속성과 상응·상극할 때 피해 배율에 반영됩니다."
      );
    }
    if (result.hp_preview) {
      lines.push(
        "",
        "초기 자원 계산",
        `초기 경지: ${result.hp_preview.initial_realm} ${result.hp_preview.initial_substage}`,
        `최대 HP: ${result.hp_preview.final_max_hp} (STA 반영 +${result.hp_preview.sta_component})`,
        `최대 MP: ${result.hp_preview.final_max_mp}`,
        `경맥/단전 용량: ${result.hp_preview.meridian_capacity}/${result.hp_preview.dantian_capacity}`
      );
    }
    if (result.unclassified_rolls && Object.keys(result.unclassified_rolls).length) {
      lines.push("", "분류 규칙 미확정 원시 판정");
      Object.entries(result.unclassified_rolls).forEach(([key, value]) => {
        lines.push(`- ${key}: ${value.die} ${value.roll} (유형·효과 미판정)`);
      });
    }
    const statusLabels = {
      resolved: "확정",
      raw_roll_only: "원시 주사위만 확보",
      rarity_classified_subtype_unresolved: "희귀도 판정 완료·세부 유형 미확정",
      resolved_type_effect_unresolved: "유형 판정 완료·수치 효과 미확정",
      partial: "일부 계산",
      unresolved: "미확정"
    };
    lines.push("", "캐릭터 생성 항목별 판정 상태");
    Object.entries(result.creation_field_status || {}).forEach(([field, entry]) => {
      lines.push(`- ${field}: ${statusLabels[entry.status] || entry.status} · ${entry.detail}`);
    });
    lines.push("", "아직 확정되지 않은 생성 항목");
    result.unresolved_creation_fields.forEach((field) => lines.push(`- ${field}`));
    if (result.roll_source === "browser_local_secure_random") {
      lines.push("", "주사위 출처: 브라우저 로컬 보안 난수");
    }
    if (isDraft) {
      lines.push("", `재굴림 사용: ${(characterCreationDraft?.rerolled_fields || []).length}/2`, "확정 전까지 이 초안의 주사위 결과가 브라우저 저장소에 유지됩니다.");
    } else {
      lines.push("", "이 결과는 판정 참고용이며 캐릭터나 캠페인에 반영되지 않았습니다.");
    }
    return lines.join("\n");
  };


  function displayCharacterCreationDraft(payload) {
    characterCreationDraft = payload.draft;
    if (!characterCreationDraft) {
      characterDraftControls.hidden = true;
      campaignCreateSubmit.disabled = false;
      return;
    }
    campaignCreateForm.querySelector("input[name='name']").value = characterCreationDraft.name;
    campaignCreateForm.querySelector("input[name='age']").value = characterCreationDraft.age;
    campaignCreateForm.querySelector("input[name='gender']").value = characterCreationDraft.gender;
    backgroundSelect.value = characterCreationDraft.background_id;
    renderStartingBackground();
    campaignCreateSubmit.disabled = true;
    for (const input of campaignCreateForm.querySelectorAll("input")) input.disabled = true;
    backgroundSelect.disabled = true;
    characterDraftControls.hidden = false;
    characterDraftStatus.textContent = `재굴림 ${characterCreationDraft.rerolled_fields.length}/2회 사용 · ${backgroundSelect.selectedOptions[0]?.textContent || "선택한 배경"}`;
    characterRerollButton.disabled = characterCreationDraft.rerolled_fields.length >= 2;
    characterRerollField.querySelectorAll("option").forEach(option => {
      option.disabled = characterCreationDraft.rerolled_fields.includes(option.value);
    });
    previewResult.textContent = renderCharacterPreview(payload.preview, true);
  }

  characterRerollButton.addEventListener("click", async () => {
    if (!characterCreationDraft) return;
    characterRerollButton.disabled = true;
    characterDraftStatus.textContent = "로컬 엔진에서 주사위 재굴림 중...";
    try {
      await window.localGameEngine.reroll(characterRerollField.value, characterCreationDraft.created_at_shijin);
      displayCharacterCreationDraft(await window.localGameEngine.previewCharacterCreationDraft());
    } catch (error) {
      characterDraftStatus.textContent = "재굴림 실패: " + error.message;
      characterRerollButton.disabled = false;
    }
  });
  characterConfirmButton.addEventListener("click", async () => {
    if (!characterCreationDraft) return;
    characterConfirmButton.disabled = true;
    characterDraftStatus.textContent = "정본 규칙으로 초기 세계를 구성하고 로컬 저장 중...";
    try {
      await window.localGameEngine.confirm(characterCreationDraft.created_at_shijin);
      try { window.sessionStorage.setItem("wuxia:auto-resume-after-character-confirm", "1"); } catch {}
      document.getElementById("wuxia-title-screen")?.setAttribute("hidden", "");
      resetGmAiSession();
      characterCreationDraft = null;
      existingSaveChoice.hidden = true;
      playerReadModel = await window.localGameEngine.readPlayerView();
      document.body.classList.add("game-active");
      campaignCreateCard.hidden = true;
      window.setGameMenuVisible?.(true);
      document.querySelector(".data-pending").hidden = true;
      accountStatus.textContent = "캐릭터 생성 완료 · 로컬 세계 초기화 및 자동 저장 완료";
      renderPlayerPanel(0);
    } catch (error) {
      characterDraftStatus.textContent = "캐릭터 확정 실패: " + error.message;
      characterConfirmButton.disabled = false;
    }
  });
  const randomRollButton = document.getElementById("random-character-roll");
  randomRollButton.addEventListener("click", async () => {
    randomRollButton.disabled = true;
    previewResult.textContent = "로컬 엔진에서 주사위 판정을 진행하는 중...";
    try {
      const result = await window.localGameEngine.randomCharacterRollPreview(backgroundSelect.value || null);
      const rolls = {
        talent_roll: result.talent.roll, STR: result.core_stats.STR.roll, AGI: result.core_stats.AGI.roll,
        STA: result.core_stats.STA.roll, DUR: result.core_stats.DUR.roll, SENSE: result.core_stats.SENSE.roll,
        ...Object.fromEntries((result.weapon_affinities || []).map(item => [`weapon_affinity_roll__${item.weapon_type}`, item.roll])),
        constitution_roll: result.constitution_rarity.roll,
        yin_yang_roll: result.yin_yang_tendency.roll
      };
      Object.entries(rolls).forEach(([name, value]) => { previewForm.elements.namedItem(name).value = value; });
      previewResult.textContent = renderCharacterPreview(result);
    } catch (error) { previewResult.textContent = "주사위 판정 실패: " + error.message; }
    finally { randomRollButton.disabled = false; }
  });
  previewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!previewForm.reportValidity()) return;
    const values = new FormData(previewForm);
    const payload = {
      talent_roll: Number(values.get("talent_roll")),
      core_stat_rolls: { STR: Number(values.get("STR")), AGI: Number(values.get("AGI")), STA: Number(values.get("STA")), DUR: Number(values.get("DUR")), SENSE: Number(values.get("SENSE")) },
      weapon_type: "검",
      background_id: backgroundSelect.value || undefined,
      weapon_affinity_rolls: Object.fromEntries(weaponAffinityTypes.map(kind => [kind, Number(values.get(`weapon_affinity_roll__${kind}`))])),
      weapon_affinity_roll: Number(values.get("weapon_affinity_roll__검")),
      constitution_roll: Number(values.get("constitution_roll")),
      yin_yang_roll: Number(values.get("yin_yang_roll"))
    };
    previewResult.textContent = "로컬 규칙으로 판정 중...";
    try {
      const result = await window.localGameEngine.previewCharacterRolls(payload);
      previewResult.textContent = renderCharacterPreview(result);
    } catch (error) { previewResult.textContent = "판정 실패: " + error.message; }
  });
  connectApi();
  connectAccount();
})();
