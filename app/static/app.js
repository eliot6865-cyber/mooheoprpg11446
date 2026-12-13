(() => {
  "use strict";

  const panels = [
    ["기본 상태", "날짜·시각·연호·황제·계절·날씨·위치·경지·HP/MP·은자·상태·목표."],
    ["상세 능력치", "STR, AGI, STA, DUR, SENSE 순서로 수치·XP·효과를 조회합니다."],
    ["신체 상태", "신체 부위별 부상·심각도·효과·회복 상태를 조회합니다."],
    ["무공", "심법·공격·방어·경공, 숙련도·초식·MP·효과·습득 경위를 조회합니다."],
    ["장비", "장착/휴대 장비, 성능·효과·이력·소유권과 보유 상태를 조회합니다."],
    ["인벤토리", "돈·영약·약재·서적·상품·수량·무게·효과·사용 조건을 조회합니다."],
    ["인물 도감", "확인된 인물 정보만 신뢰도와 함께 조회하며 숨겨진 정보는 표시하지 않습니다."],
    ["무공 도감", "확인된 무공의 종류·등급·초식·장단점·습득/숙련 정보를 조회합니다."],
    ["장비 도감", "장비의 외형·재료·성능·상성·획득 경위·소유권·전승을 조회합니다."],
    ["지역 도감", "방문한 지역의 지리·기후·교통·특산·세력·인물·위험·사건을 조회합니다."],
    ["은원 도감", "은혜·빚·약속·원한·상태·위험·출처를 호감/적대와 분리해 조회합니다."],
    ["전투 기록", "라운드·주사위·HP/MP/AP·무공·피해·부상·깨달음·목격자를 조회합니다."],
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
    ["전투 준비·전술", "상대 정보·환경·HP/MP·부상·장비·무공·거리·계획·정보 신뢰도를 조회합니다."],
    ["제작·연구", "제작·연구의 재료·도구·시설·조건·진행·예상 결과·실패 위험·이력을 조회합니다."],
    ["감정·관찰", "확인/추정/미확인 결과와 정보 신뢰도를 표시합니다. 실제 행동은 별도 규칙을 따릅니다."],
    ["기연·비밀 탐색", "발견한 단서·지도·소문·위험을 조회하며 미발견 비밀과 보상은 숨깁니다."],
    ["서신·연락", "발신자·수신자·발송 시각·수단·도착 시간·상태·내용을 조회합니다."],
    ["종합 기록·통계", "연대기·성장·전투·지역 방문·관계·재정·업적·세계 영향력을 조회합니다."],
    ["도움말·게임 안내", "전체 메뉴와 전투·성장·무공·지도 등 분야별 안내를 표시합니다."]
  ];

  let playerReadModel = null;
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
    16: ["save_records", "계정별 저장본과 검증 상태"],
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
  function populateInformationShareOptions() {
    const select = document.getElementById("information-share-source");
    const previous = select.value;
    select.replaceChildren();
    for (const info of (playerReadModel?.known_information || [])) {
      const option = document.createElement("option");
      option.value = info.information_id;
      option.textContent = `${info.summary || info.information_id} · ${info.information_id}`;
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
    if (!playerTravelDestinationList || !playerReadModel) return;
    playerTravelDestinationList.replaceChildren();
    const destinations = playerReadModel.direct_travel_destinations || [];
    const isTraveling = (playerReadModel.player_travel || []).some(item => item.status === "이동중");
    if (!destinations.length) {
      const empty = document.createElement("p");
      empty.textContent = "현재 위치에서 직접 연결된 목적지가 없습니다. 다른 알려진 목적지 ID를 입력하면 서버가 전체 경로망에서 확인합니다.";
      playerTravelDestinationList.append(empty);
      return;
    }
    for (const destination of destinations) {
      const row = document.createElement("div");
      row.className = "travel-destination-option";
      const label = document.createElement("span");
      label.textContent = `${destination.location_id} · 직접 연결 경로 ${destination.route_count}개`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "preview-submit";
      button.textContent = "목적지 입력";
      button.disabled = isTraveling;
      button.addEventListener("click", () => {
        playerTravelDestination.value = destination.location_id;
        playerTravelDestination.focus();
        playerTravelResult.textContent = `목적지 ${destination.location_id} 선택됨 · 이동 시작을 누르면 서버가 최단 경로와 소지 중량을 검증합니다.`;
      });
      row.append(label, button);
      playerTravelDestinationList.append(row);
    }
  }

  let savePanelRequest = 0;

  async function renderSavePanel() {
    const requestId = ++savePanelRequest;
    playerDataDescription.textContent = "인증된 계정의 저장 메타데이터만 표시합니다. 검증 통과 저장본만 활성화하거나 롤백할 수 있습니다.";
    playerDataContent.textContent = "계정별 저장본 목록을 불러오는 중...";
    try {
      const response = await fetch("/api/v1/player/saves", {
        headers: { Accept: "application/json" },
        credentials: "same-origin"
      });
      const result = await response.json();
      if (requestId !== savePanelRequest || currentPanelIndex !== 16) return;
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerDataContent.replaceChildren();
      const status = document.createElement("p");
      status.textContent = result.activation_available
        ? "검증 규칙이 연결되어 있습니다. 저장본의 검증 상태를 확인한 뒤 작업할 수 있습니다."
        : (result.activation_blocker || "검증 규칙 설정이 필요합니다.");
      playerDataContent.append(status);
      const saves = Array.isArray(result.saves) ? result.saves : [];
      if (saves.length === 0) {
        const empty = document.createElement("p");
        empty.textContent = "저장본이 없습니다.";
        playerDataContent.append(empty);
        return;
      }
      for (const save of saves) {
        const card = document.createElement("section");
        card.className = "data-record";
        const heading = document.createElement("strong");
        heading.textContent = `저장본 v${save.save_version} · ${save.validation_result}`;
        const detail = document.createElement("p");
        detail.textContent = `ID: ${save.save_id} · 생성: ${save.created_at} · 게임 시각: ${save.in_game_datetime || "미기록"}`;
        card.append(heading, detail);
        const isVerified = ["검증 통과", "롤백 완료"].includes(save.validation_result);
        if (result.activation_available && isVerified) {
          for (const [action, label] of [
            ["restore", "검증본 활성화"],
            ["rollback", "이 저장본으로 롤백"]
          ]) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "preview-submit";
            button.textContent = label;
            button.addEventListener("click", async () => {
              const prompt = action === "rollback"
                ? "선택한 검증 저장본으로 현재 진행 상태를 되돌릴까요? 롤백 이력은 새 저장본으로 남습니다."
                : "선택한 검증 저장본을 현재 플레이 세션으로 활성화할까요?";
              if (!window.confirm(prompt)) return;
              button.disabled = true;
              button.textContent = "처리 중...";
              try {
                const actionResponse = await fetch(`/api/v1/player/saves/${encodeURIComponent(save.save_id)}/${action}`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json", Accept: "application/json" },
                  credentials: "same-origin",
                  body: JSON.stringify({})
                });
                const actionResult = await actionResponse.json();
                if (!actionResponse.ok) {
                  throw new Error(typeof actionResult.detail === "string" ? actionResult.detail : JSON.stringify(actionResult.detail));
                }
                await renderSavePanel();
              } catch (error) {
                button.disabled = false;
                button.textContent = label;
                window.alert(`저장본 처리 실패: ${error.message}`);
              }
            });
            card.append(button);
          }
        }
        playerDataContent.append(card);
      }
    } catch (error) {
      if (requestId === savePanelRequest && currentPanelIndex === 16) {
        playerDataContent.textContent = `저장본 목록 조회 실패: ${error.message}`;
      }
    }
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
        const target = nav.querySelectorAll(".panel-link")[targetIndex];
        if (target) target.click();
      });
      helpPanelLinks.append(button);
    }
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
      const label = `${injury.name || injury.injury_id} · ${injury.severity || "심각도 미상"}`;
      injuryCompleteTarget.append(makeOption(injury.injury_id, label));
    });
    active.forEach((injury) => {
      const label = `${injury.name || injury.injury_id} · ${injury.severity || "심각도 미상"}`;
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

  function renderPlayerPanel(index) {
    if (!playerReadModel && index !== 16 && index !== 28) return;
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
    familyCreateControls.hidden = index !== 27;
    combatControls.hidden = index !== 11;
    trainingControls.hidden = index !== 17 && index !== 3;
    playerDeathControls.hidden = true;
    helpPanelControls.hidden = index !== 28;
    if (index === 26) populateInformationShareOptions();
    if (playerReadModel?.player_death?.is_dead) {
      playerDataTitle.textContent = "주인공 사망";
      playerDataDescription.textContent = "사망이 확정되었습니다. 자동 승계는 없으며, 플레이 종료 또는 사망 이전의 가장 최근 검증 저장본 복원을 선택해야 합니다.";
      playerDataContent.textContent = JSON.stringify(playerReadModel.player_death, null, 2);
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
    if (index === 28) {
      playerDataTitle.textContent = panels[index][0];
      playerDataDescription.textContent = "전투·성장·무공·지도 분야별 바로가기를 제공합니다. 실제 기록과 규칙은 각 패널에서 확인합니다.";
      playerDataContent.textContent = "도움말은 화면 탐색만 수행하며 세계 시계, AP/MP, 화폐 및 아이템을 변경하지 않습니다.";
      playerDataPanel.hidden = false;
      renderHelpPanel();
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
      playerDataContent.textContent = "현재 서버가 제공하는 안전한 플레이어 읽기 모델에 해당 항목이 없습니다.";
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
        ? { travel_records: value, available_destinations: playerReadModel.travel_destinations || [] }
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
      playerDataContent.textContent = JSON.stringify(displayedValue ?? null, null, 2);
    }
    playerDataPanel.hidden = false;
  }

  const nav = document.getElementById("panel-navigation");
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
  const campaignCreateForm = document.getElementById("campaign-create-form");
  const campaignCreateResult = document.getElementById("campaign-create-result");
  const campaignCreateSubmit = document.getElementById("campaign-create-submit");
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
  async function loadStartingBackgrounds() {
    try {
      const response = await fetch("/api/v1/campaign/blueprint", { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error("시작 배경을 불러오지 못했습니다.");
      const blueprint = await response.json();
      startingBackgrounds = blueprint.starting_backgrounds || [];
      backgroundSelect.replaceChildren();
      for (const item of startingBackgrounds) {
        const option = document.createElement("option");
        option.value = item.background_id;
        option.textContent = item.label;
        backgroundSelect.append(option);
      }
      renderStartingBackground();
    } catch (_error) {
      backgroundSelect.replaceChildren();
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "시작 배경을 불러오지 못했습니다.";
      backgroundSelect.append(option);
      backgroundDetails.textContent = "API 연결을 확인해 주세요.";
    }
  }
  backgroundSelect.addEventListener("change", renderStartingBackground);
  loadStartingBackgrounds();
  loginButton.addEventListener("click", () => {
    window.location.assign("/api/v1/auth/kakao/login");
  });
  logoutButton.addEventListener("click", async () => {
    logoutButton.disabled = true;
    try {
      const response = await fetch("/api/v1/auth/logout", { method: "POST" });
      if (!response.ok) throw new Error("로그아웃 요청 실패");
      window.location.reload();
    } catch (error) {
      accountStatus.textContent = error.message;
      logoutButton.disabled = false;
    }
  });

  async function connectAccount() {
    try {
      const response = await fetch("/api/v1/auth/me", {
        headers: { Accept: "application/json" },
        credentials: "same-origin"
      });
      if (response.status === 401) {
        accountStatus.textContent = "로그인되지 않음";
        loginButton.hidden = false;
        logoutButton.hidden = true;
        campaignCreateCard.hidden = true;
        return;
      }
      if (!response.ok) throw new Error("계정 확인 실패");
      const account = await response.json();
      accountStatus.textContent = "카카오 계정 연결됨 · 캐릭터 생성 대기";
      loginButton.hidden = true;
      logoutButton.hidden = false;
      const playerResponse = await fetch("/api/v1/player/view", {
        headers: { Accept: "application/json" },
        credentials: "same-origin"
      });
      if (playerResponse.ok) {
        playerReadModel = await playerResponse.json();
        document.querySelector(".data-pending").hidden = true;
        accountStatus.textContent = "카카오 계정 · 플레이어 데이터 연결됨";
        campaignCreateCard.hidden = true;
        renderPlayerPanel(0);
      } else if (playerResponse.status === 409) {
        campaignCreateCard.hidden = false;
        const draftResponse = await fetch("/api/v1/character-creation/draft", {
          headers: { Accept: "application/json" }, credentials: "same-origin"
        });
        if (draftResponse.ok) {
          const draftPayload = await draftResponse.json();
          if (draftPayload.draft) {
            displayCharacterCreationDraft(draftPayload);
            accountStatus.textContent = "카카오 계정 연결됨 · 저장된 캐릭터 생성 초안 불러옴";
          } else {
            accountStatus.textContent = "카카오 계정 연결됨 · 첫 캐릭터 생성 가능";
          }
        } else {
          accountStatus.textContent = "카카오 계정 연결됨 · 캐릭터 생성 초안 조회 실패";
        }
      } else if (playerResponse.status === 503) {
        campaignCreateCard.hidden = true;
        accountStatus.textContent = "저장본 복원 검증 대기 · 저장 목록 확인 가능";
        renderPlayerPanel(16);
      } else {
        accountStatus.textContent = "카카오 계정 연결됨 · 플레이어 조회 대기";
      }
    } catch (_error) {
      accountStatus.textContent = "계정 연결 상태 확인 실패";
    }
  }

  campaignCreateForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!campaignCreateForm.reportValidity()) return;
    if (!backgroundSelect.value) {
      campaignCreateResult.textContent = "시작 배경을 먼저 선택해 주세요.";
      return;
    }
    const values = new FormData(campaignCreateForm);
    const payload = {
      background_id: backgroundSelect.value,
      name: String(values.get("name")).trim(),
      age: Number(values.get("age")),
      gender: String(values.get("gender")).trim()
    };
    campaignCreateSubmit.disabled = true;
    campaignCreateResult.textContent = "서버에서 캐릭터를 생성하고 있습니다...";
    try {
      const response = await fetch("/api/v1/character-creation/draft", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      displayCharacterCreationDraft(result);
      campaignCreateResult.textContent = "생성 초안을 계정 세션에 저장했습니다. 판정 결과를 확인하고 최대 2개 항목까지 재굴림할 수 있습니다.";
    } catch (error) {
      campaignCreateResult.textContent = `캐릭터 생성 실패: ${error.message}`;
    } finally {
      campaignCreateSubmit.disabled = Boolean(characterCreationDraft);
    }
  });

  injuryTreatmentTarget.addEventListener("change", populateSelectedInjuryConditions);

  injuryConditionForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!injuryConditionForm.reportValidity() || !playerReadModel) return;
    const injuryId = injuryTreatmentTarget.value;
    const condition = injuryTreatmentCondition.value;
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    injuryActionResult.textContent = "현지 의원의 치료 조건 수행 여부를 확인하는 중...";
    const submit = injuryConditionForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/injuries/record-treatment-condition", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          injury_id: injuryId,
          condition,
          expected_world_tick: expectedWorldTick
        })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      playerReadModel = result.player;
      populateInjuryTreatmentOptions();
      renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = `치료 조건 기록 완료: ${condition}. 부상은 아직 치료 중이 아닙니다.`;
    } catch (error) {
      injuryActionResult.textContent = `치료 조건 기록 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  injuryBeginTreatmentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!injuryBeginTreatmentForm.reportValidity() || !playerReadModel) return;
    const injuryId = injuryBeginTarget.value;
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    injuryActionResult.textContent = "치료 선결 조건의 서버 사건 증거를 확인하는 중...";
    const submit = injuryBeginTreatmentForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/injuries/begin-treatment", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ injury_id: injuryId, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      playerReadModel = result.player;
      populateInjuryTreatmentOptions();
      renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "치료가 시작되었습니다. 실제 회복량과 기간은 별도 정본 판정이 필요합니다.";
    } catch (error) {
      injuryActionResult.textContent = `치료 시작 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  injuryItemTarget.addEventListener("change", populateTreatmentItemOptions);
  injuryItemCondition.addEventListener("change", populateTreatmentItemOptions);

  injuryUseItemForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!injuryUseItemForm.reportValidity() || !playerReadModel) return;
    const payload = {
      injury_id: injuryItemTarget.value,
      condition: injuryItemCondition.value,
      item_id: injuryItemId.value,
      expected_world_tick: playerReadModel.dashboard.world_clock.tick
    };
    injuryActionResult.textContent = "약재 소지·효능·수량과 의원의 처치 가능 여부를 검증하는 중...";
    const submit = injuryUseItemForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/injuries/use-treatment-item", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      playerReadModel = result.player;
      populateInjuryTreatmentOptions();
      renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "약재 1개를 소비하고 의료 NPC가 수행한 치료 조건을 사건으로 기록했습니다.";
    } catch (error) {
      injuryActionResult.textContent = `약재 사용 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  injuryCompleteTreatmentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!injuryCompleteTreatmentForm.reportValidity() || !playerReadModel) return;
    const injuryId = injuryCompleteTarget.value;
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    injuryActionResult.textContent = "치료 경과 시간과 현지 의원의 진료 가능 여부를 확인하는 중...";
    const submit = injuryCompleteTreatmentForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/injuries/complete-treatment", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ injury_id: injuryId, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      playerReadModel = result.player;
      populateInjuryTreatmentOptions();
      renderPlayerPanel(currentPanelIndex);
      injuryActionResult.textContent = "치료 완료 판정이 기록되었습니다. HP 회복이나 후유증 제거는 별도 효과로 자동 처리하지 않습니다.";
    } catch (error) {
      injuryActionResult.textContent = `치료 완료 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  familyCreateForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!familyCreateForm.reportValidity() || !playerReadModel) return;
    const familyName = document.getElementById("family-create-name").value.trim();
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    familyCreateResult.textContent = "가문 창설 처리 중...";
    const submit = familyCreateForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/create-family", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ name: familyName, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      familyCreateResult.textContent = `${result.name} 가문 창설 완료 · 창설자 겸 초대 가주`;
      familyCreateForm.reset();
    } catch (error) {
      familyCreateResult.textContent = `가문 창설 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  currencyGiftForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!currencyGiftForm.reportValidity() || !playerReadModel) return;
    const recipientId = document.getElementById("currency-gift-recipient").value.trim();
    const amountWen = Number(document.getElementById("currency-gift-amount").value);
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    currencyGiftResult.textContent = "증여 처리 중...";
    const submit = currencyGiftForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/gift-currency", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          recipient_id: recipientId,
          amount_wen: amountWen,
          expected_world_tick: expectedWorldTick
        })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      currencyGiftResult.textContent = `${amountWen.toLocaleString("ko-KR")}문 증여 완료 · 현재 잔액 ${playerReadModel.economy.balance_wen.toLocaleString("ko-KR")}문`;
      currencyGiftForm.reset();
    } catch (error) {
      currencyGiftResult.textContent = `증여 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  inventoryTransferForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!inventoryTransferForm.reportValidity() || !playerReadModel) return;
    const itemId = inventoryTransferItem.value;
    const recipientId = document.getElementById("inventory-transfer-recipient").value.trim();
    if (!itemId) {
      inventoryTransferResult.textContent = "증여 가능한 물품이 없습니다.";
      return;
    }
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    inventoryTransferResult.textContent = "물품 소유권·보유권·위치 확인 중...";
    const submit = inventoryTransferForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/transfer-item", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          item_id: itemId,
          recipient_id: recipientId,
          expected_world_tick: expectedWorldTick
        })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      inventoryTransferResult.textContent = `${result.item.name} ${result.item.quantity}개 전체 증여 완료 · 받는 인물 ${recipientId}`;
      inventoryTransferForm.reset();
      populateInventoryTransferOptions();
    } catch (error) {
      inventoryTransferResult.textContent = `물품 증여 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  informationShareForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!informationShareForm.reportValidity() || !playerReadModel) return;
    const recipientId = document.getElementById("information-share-recipient").value.trim();
    const sourceInformationId = document.getElementById("information-share-source").value;
    if (!sourceInformationId) {
      informationShareResult.textContent = "전달할 확인 정보가 없습니다.";
      return;
    }
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    informationShareResult.textContent = "정보 전달 중...";
    const submit = informationShareForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/share-information", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          recipient_id: recipientId,
          source_information_id: sourceInformationId,
          expected_world_tick: expectedWorldTick
        })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      informationShareResult.textContent = `정보 전달 완료 · 전달 방식: 정확 전달 · 상대의 믿음 여부는 미판정`;
      informationShareForm.reset();
    } catch (error) {
      informationShareResult.textContent = `정보 전달 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  questAcceptForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!questAcceptForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-accept-id").value.trim();
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    questAcceptResult.textContent = "퀘스트 수락 처리 중...";
    const submit = questAcceptForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/accept-quest", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ quest_id: questId, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      questAcceptResult.textContent = `퀘스트 ${questId} 수락 완료 · 계정 SQLite 자동 저장`;
      questAcceptForm.reset();
    } catch (error) {
      questAcceptResult.textContent = `퀘스트 수락 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  questCompleteForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!questCompleteForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-complete-id").value.trim();
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    questCompleteResult.textContent = "정본 목표 증거를 확인하고 있습니다...";
    const submit = questCompleteForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/complete-quest", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ quest_id: questId, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      questCompleteResult.textContent = result.quest_status === "완료"
        ? `퀘스트 ${questId} 완료 · 전체 참여자 종결 확인`
        : `퀘스트 ${questId} 내 참여 완료 · 다른 참여자의 진행은 유지`;
      questCompleteForm.reset();
    } catch (error) {
      questCompleteResult.textContent = `완료 판정 보류: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  questAbandonForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!questAbandonForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-abandon-id").value.trim();
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    questAbandonResult.textContent = "퀘스트 포기 처리 중...";
    const submit = questAbandonForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/abandon-quest", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ quest_id: questId, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      questAbandonResult.textContent = `퀘스트 ${questId} 포기 완료 · 선점 상태는 정본 규칙에 따라 해제`;
      questAbandonForm.reset();
    } catch (error) {
      questAbandonResult.textContent = `퀘스트 포기 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  questClaimForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!questClaimForm.reportValidity() || !playerReadModel) return;
    const questId = document.getElementById("quest-claim-id").value.trim();
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    questClaimResult.textContent = "정본 보상 수령 조건을 확인하고 있습니다...";
    const submit = questClaimForm.querySelector("button[type='submit']");
    submit.disabled = true;
    try {
      const response = await fetch("/api/v1/player/actions/claim-quest-item-reward", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ quest_id: questId, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      renderPlayerPanel(currentPanelIndex);
      const claimedItems = Array.isArray(result.items)
        ? result.items
        : (result.item ? [result.item] : []);
      const claims = Array.isArray(result.claims)
        ? result.claims
        : (result.claim ? [result.claim] : []);
      const zeroShareCount = claims.filter(claim => claim.quantity === 0).length;
      if (claimedItems.length) {
        const itemSummary = claimedItems
          .map(item => `${item.name} ${item.quantity}개`)
          .join(", ");
        const zeroShareNote = zeroShareCount
          ? ` · 배분 0개 기록 ${zeroShareCount}건`
          : "";
        questClaimResult.textContent = `보상 수령 완료: ${itemSummary} · 현재 위치에 귀속${zeroShareNote}`;
      } else {
        questClaimResult.textContent = "모든 보상 배분 결과 수량 0개 · 중복 수령 방지 기록 완료";
      }
      questClaimForm.reset();
    } catch (error) {
      questClaimResult.textContent = `보상 수령 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  refreshPlayerViewButton.addEventListener("click", async () => {
    refreshPlayerViewButton.disabled = true;
    worldTimeActionResult.textContent = "계정의 최신 플레이 상태를 조회하고 있습니다...";
    try {
      const response = await fetch("/api/v1/player/view", {
        headers: { Accept: "application/json" },
        credentials: "same-origin"
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result;
      worldTimeActionResult.textContent =
        `플레이 상태를 새로 불러왔습니다. 현재: ${playerReadModel.dashboard.world_clock.datetime}`;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) {
      worldTimeActionResult.textContent = `새로고침 실패: ${error.message}`;
    } finally {
      refreshPlayerViewButton.disabled = false;
    }
  });

  advanceWorldTimeButton.addEventListener("click", async () => {
    if (!playerReadModel) return;
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    advanceWorldTimeButton.disabled = true;
    worldTimeActionResult.textContent = "정본 세계 시계와 NPC 일정을 처리하고 있습니다...";
    try {
      const response = await fetch("/api/v1/player/actions/advance-time", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ elapsed_shijin: 1, expected_world_tick: expectedWorldTick })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      worldTimeActionResult.textContent =
        `세계 시계가 ${result.elapsed_shijin}시진 진행되었습니다. 현재: ${playerReadModel.dashboard.world_clock.datetime}`;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) {
      worldTimeActionResult.textContent = `시간 진행 실패: ${error.message}`;
    } finally {
      advanceWorldTimeButton.disabled = false;
    }
  });

  playerRecoveryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!playerRecoveryForm.reportValidity() || !playerReadModel) return;
    const activity = document.getElementById("player-recovery-activity").value;
    const elapsedShijin = Number(document.getElementById("player-recovery-duration").value);
    const expectedWorldTick = playerReadModel.dashboard.world_clock.tick;
    const submit = playerRecoveryForm.querySelector("button[type='submit']");
    submit.disabled = true;
    playerRecoveryResult.textContent = "정본 세계 시계·NPC 일정·회복을 하나의 전이로 처리하고 있습니다...";
    try {
      const response = await fetch("/api/v1/player/actions/recover", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          activity,
          elapsed_shijin: elapsedShijin,
          expected_world_tick: expectedWorldTick
        })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      playerReadModel = result.player;
      const labels = { rest: "일반 휴식", sleep: "수면", meditation: "집중 좌공" };
      const character = playerReadModel.dashboard.character;
      playerRecoveryResult.textContent =
        `${labels[result.activity]} ${result.elapsed_shijin}시진 완료 · HP ${character.hp}/${character.max_hp} · MP ${character.mp}/${character.max_mp} · ${playerReadModel.dashboard.world_clock.datetime}`;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) {
      playerRecoveryResult.textContent = `활동 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });


  playerDeathEndButton.addEventListener("click", () => {
    playerGameEnded = true;
    renderPlayerPanel(currentPanelIndex);
  });

  playerDeathRestoreButton.addEventListener("click", async () => {
    if (!playerReadModel?.player_death?.is_dead || playerDeathRestoreBusy) return;
    playerDeathRestoreBusy = true;
    playerDeathRestoreButton.disabled = true;
    playerDeathResult.textContent = "계정 저장본 중 사망 이전의 가장 최근 검증 완료본을 확인하고 있습니다...";
    try {
      const savesResponse = await fetch("/api/v1/player/saves", {
        headers: { Accept: "application/json" }, credentials: "same-origin"
      });
      const savesPayload = await savesResponse.json();
      if (!savesResponse.ok) throw new Error(savesPayload.detail || "저장본 목록을 불러오지 못했습니다.");
      const eligible = (savesPayload.saves || [])
        .filter(save => save.validation_result === "검증 통과" && save.player_deceased !== true)
        .sort((a, b) => b.save_version - a.save_version);
      const target = eligible[0];
      if (!target) throw new Error("사망 이전의 검증 완료 저장본이 없습니다. 외부 검증이 완료된 저장본이 있어야 복원할 수 있습니다.");
      const rollbackResponse = await fetch(`/api/v1/player/saves/${encodeURIComponent(target.save_id)}/rollback`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ expected_world_tick: playerReadModel.dashboard.world_clock.tick })
      });
      const rollbackPayload = await rollbackResponse.json();
      if (!rollbackResponse.ok) throw new Error(rollbackPayload.detail || "저장본 복원에 실패했습니다.");
      const viewResponse = await fetch("/api/v1/player/view", {
        headers: { Accept: "application/json" }, credentials: "same-origin"
      });
      const restoredView = await viewResponse.json();
      if (!viewResponse.ok) throw new Error(restoredView.detail || "복원된 플레이 상태를 불러오지 못했습니다.");
      if (restoredView.player_death?.is_dead) throw new Error("선택한 저장본에도 사망 상태가 기록되어 있어 플레이를 재개할 수 없습니다.");
      playerReadModel = restoredView;
      playerGameEnded = false;
      playerDeathResult.textContent = `저장본 ${target.save_id} (버전 ${target.save_version})으로 복원했습니다.`;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) {
      playerDeathResult.textContent = `복원할 수 없습니다: ${error.message}`;
    } finally {
      playerDeathRestoreBusy = false;
      playerDeathRestoreButton.disabled = false;
    }
  });

  function wireCombatForm(formId, endpoint, resultLabel) {
    const form = document.getElementById(formId);
    if (!form) return;
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!playerReadModel || !form.reportValidity()) return;
      const values = Object.fromEntries(new FormData(form).entries());
      const payload = {
        ...values,
        expected_world_tick: playerReadModel.dashboard.world_clock.tick
      };
      if (formId === "combat-start-form") {
        const opponentIds = String(values.opponent_ids || "")
          .split(",").map(value => value.trim()).filter(Boolean);
        if (opponentIds.length) payload.opponent_ids = opponentIds;
        else delete payload.opponent_ids;
      }
      if (formId === "combat-response-form") {
        for (const field of ["martial_art_id", "technique_id", "counter_martial_art_id", "counter_technique_id"]) {
          if (!String(payload[field] || "").trim()) delete payload[field];
        }
      }
      const submit = form.querySelector("button[type='submit']");
      const resultNode = document.getElementById("combat-action-result");
      submit.disabled = true;
      resultNode.textContent = `${resultLabel} 처리 중... 서버에서 전투 규칙과 자원을 검증합니다.`;
      try {
        const response = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          credentials: "same-origin",
          body: JSON.stringify(payload)
        });
        const result = await response.json();
        if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
        playerReadModel = result.player;
        resultNode.textContent = `${resultLabel} 완료. 전투 기록과 대기 응답을 갱신했습니다.`;
        renderPlayerPanel(currentPanelIndex);
      } catch (error) {
        resultNode.textContent = `${resultLabel} 실패: ${error.message}`;
      } finally {
        submit.disabled = false;
      }
    });
  }

  wireCombatForm("combat-start-form", "/api/v1/player/actions/combat/start", "전투 시작");
  wireCombatForm("combat-attack-form", "/api/v1/player/actions/combat/attack", "플레이어 공격");
  wireCombatForm("combat-defense-form", "/api/v1/player/actions/combat/activate-defense", "능동 방어");
  wireCombatForm("combat-passive-defense-form", "/api/v1/player/actions/combat/activate-passive-defense", "수동 방어");
  wireCombatForm("combat-npc-turn-form", "/api/v1/player/actions/combat/npc-turn", "NPC 행동");
  wireCombatForm("combat-response-form", "/api/v1/player/actions/combat/respond", "피격 응답");
  wireCombatForm("combat-status-recovery-form", "/api/v1/player/actions/combat/recover-status", "상태 회복");


  const trainingForm = document.getElementById("training-form");
  trainingForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!playerReadModel || !trainingForm.reportValidity()) return;
    const values = Object.fromEntries(new FormData(trainingForm).entries());
    const payload = {
      ...values,
      elapsed_shijin: Number(values.elapsed_shijin),
      expected_world_tick: playerReadModel.dashboard.world_clock.tick
    };
    if (!payload.technique_id) delete payload.technique_id;
    const submit = trainingForm.querySelector("button[type='submit']");
    const resultNode = document.getElementById("training-action-result");
    submit.disabled = true;
    resultNode.textContent = "수련 시간과 NPC 세계 행동을 함께 처리하고 있습니다...";
    try {
      const response = await fetch("/api/v1/player/actions/train", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      playerReadModel = result.player;
      resultNode.textContent = `${result.elapsed_shijin}시진 수련을 마쳤습니다. XP와 판정 기록은 수련 사건에서 확인하세요.`;
      renderPlayerPanel(currentPanelIndex);
    } catch (error) {
      resultNode.textContent = `수련 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });



  playerOpportunityForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!playerReadModel || !playerOpportunityForm.reportValidity()) return;
    const submit = event.submitter || playerOpportunityForm.querySelector("button[type='submit']");
    const action = submit.value === "acquire" ? "acquire" : "discover";
    submit.disabled = true;
    playerOpportunityResult.textContent = action === "acquire" ? "현장 발견 여부와 보상 조건을 확인합니다..." : "현재 위치와 기연의 공개 시기를 서버에서 확인합니다...";
    try {
      const response = await fetch(`/api/v1/player/actions/opportunities/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          opportunity_id: String(new FormData(playerOpportunityForm).get("opportunity_id")).trim(),
          quest_id: String(new FormData(playerOpportunityForm).get("quest_id") || "").trim() || null,
          expected_world_tick: playerReadModel.dashboard.world_clock.tick
        })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      playerReadModel = result.player;
      playerOpportunityResult.textContent = action === "acquire" ? "기연을 획득하고 정본 보상을 인벤토리에 기록했습니다." : "현장 발견을 기록했습니다. 획득은 별도 행동입니다.";
      renderPlayerPanel(currentPanelIndex);
    } catch (error) {
      playerOpportunityResult.textContent = `발견 실패: ${error.message}`;
    } finally {
      submit.disabled = false;
    }
  });

  async function submitPlayerTravel(path, payload, resultMessage) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      credentials: "same-origin",
      body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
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
      await submitPlayerTravel("/api/v1/player/actions/travel/start", {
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
      await submitPlayerTravel("/api/v1/player/actions/travel/stop", {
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

  panels.forEach(([name, detail], index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "panel-link";
    button.textContent = name;
    button.setAttribute("aria-pressed", index === 0 ? "true" : "false");
    button.addEventListener("click", () => {
      const marketTool = document.getElementById("market-quote-tool");
      marketTool.hidden = index !== 18;
      currentPanelIndex = index;
      nav.querySelectorAll(".panel-link").forEach((item) => {
        item.setAttribute("aria-pressed", item === button ? "true" : "false");
      });
      title.textContent = name;
      description.textContent = detail;
      breadcrumb.textContent = name;
      number.textContent = `PANEL ${String(index + 1).padStart(2, "0")} / ${panels.length}`;
      if (playerReadModel || index === 16 || index === 28) renderPlayerPanel(index);
      else playerDataPanel.hidden = true;
    });
    nav.appendChild(button);
  });
  description.textContent = panels[0][1];

  async function connectApi() {
    try {
      const [blueprintResponse, readinessResponse] = await Promise.all([
        fetch("/api/v1/campaign/blueprint", { headers: { Accept: "application/json" } }),
        fetch("/api/v1/runtime/readiness", { headers: { Accept: "application/json" } })
      ]);
      if (!blueprintResponse.ok || !readinessResponse.ok) {
        throw new Error("API response was not successful");
      }
      const blueprint = await blueprintResponse.json();
      const readiness = await readinessResponse.json();
      connection.textContent = readiness.playable_beta
        ? "게임 세션 연결"
        : "API 연결됨 · 캠페인 시작 전";
      pendingTitle.textContent = "신규 캠페인 시작 준비";
      pendingText.textContent =
        `정본 시작 시점은 ${blueprint.start.gregorian.replace("T", " ")} (${blueprint.start.shijin}), ${blueprint.start.dynasty} ${blueprint.start.emperor} · ${blueprint.start.reign}입니다. 플레이어 캐릭터와 초기 세계 상태는 아직 생성되지 않았습니다.`;
      const blockerMessages = readiness.blocker_messages || {};
      pendingFootnote.textContent =
        `실제 플레이 전 남은 연동: ${readiness.blockers.map((code) => blockerMessages[code] || code).join(" / ")} 이 화면은 임의의 캐릭터·NPC·수치 데이터를 만들지 않습니다.`;
    } catch (_error) {
      connection.textContent = "게임 API 연결 실패";
      pendingTitle.textContent = "게임 데이터 연결 대기";
      pendingText.textContent = "캠페인 API에 연결하지 못했습니다. 캐릭터와 세계 데이터는 표시하지 않습니다.";
    }
  }

  const marketForm = document.getElementById("market-quote-form");
  const marketResult = document.getElementById("market-quote-result");

  marketForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!marketForm.reportValidity()) return;
    const values = new FormData(marketForm);
    const payload = {
      base_price_wen: Number(values.get("base_price_wen")),
      supply_index: Number(values.get("supply_index")),
      demand_index: Number(values.get("demand_index")),
      regional_price_index_percent: Number(values.get("regional_price_index_percent"))
    };
    marketResult.textContent = "참고 시세 계산 중...";
    try {
      const response = await fetch("/api/v1/economy/market-quote", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      marketResult.textContent = JSON.stringify(result, null, 2);
    } catch (error) {
      marketResult.textContent = `시세 계산 실패: ${error.message}`;
    }
  });

  const barterForm = document.getElementById("barter-compare-form");
  const barterResult = document.getElementById("barter-compare-result");

  barterForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!barterForm.reportValidity()) return;
    const values = new FormData(barterForm);
    const parseValues = (raw) => {
      const parts = String(raw).split(",").map((part) => part.trim());
      if (parts.some((part) => !/^[1-9][0-9]*$/.test(part))) return null;
      return parts.map(Number);
    };
    const offered = parseValues(values.get("offered_values"));
    const requested = parseValues(values.get("requested_values"));
    if (!offered || !requested) {
      barterResult.textContent = "각 물품 가치는 1 이상의 정수로 입력하고 쉼표로 구분해 주세요.";
      return;
    }
    barterResult.textContent = "물물교환 가치 비교 중...";
    try {
      const response = await fetch("/api/v1/economy/barter-compare", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ offered_values_wen: offered, requested_values_wen: requested })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      barterResult.textContent = JSON.stringify(result, null, 2);
    } catch (error) {
      barterResult.textContent = `비교 실패: ${error.message}`;
    }
  });

  const previewForm = document.getElementById("character-roll-preview-form");
  const previewResult = document.getElementById("character-roll-preview-result");
  const renderCharacterPreview = (result, isDraft = false) => {
    const statLabels = {
      STR: "근력", AGI: "민첩", STA: "체력", DUR: "내구", SENSE: "감각"
    };
    const lines = [
      isDraft ? "캐릭터 생성 초안 · 계정 세션 저장됨" : "캐릭터 생성 미리보기 · 저장되지 않음",
      `재능: ${result.talent.grade} (D100 ${result.talent.roll})`,
      `심법 동시 보유 한도: ${result.talent.simultaneous_meditation_method_limit}개`,
      "",
      "핵심 능력치"
    ];
    Object.entries(result.core_stats).forEach(([key, value]) => {
      lines.push(`- ${statLabels[key] || key}: ${value.value} (D100 ${value.roll})`);
    });
    if (result.background) {
      lines.push("", `시작 배경: ${result.background.label}`, `출신/시작 위치: ${result.background.origin} · ${result.background.starting_location}`);
    }
    if (result.weapon_affinity) {
      const modifier = result.weapon_affinity.modifier;
      lines.push(
        "",
        `무기 적성: ${result.weapon_affinity.weapon_type} · ${result.weapon_affinity.grade} (D100 ${result.weapon_affinity.roll})`,
        `적중 보정: ${modifier.hit_bonus_percentage_points >= 0 ? "+" : ""}${modifier.hit_bonus_percentage_points}%p`,
        `피해 보정: ${modifier.damage_bonus_percent}%`
      );
    }
    if (result.constitution_rarity) {
      lines.push(
        "",
        `체질 희귀도: ${result.constitution_rarity.rarity} (D1000 ${result.constitution_rarity.roll})`,
        `세부 체질: ${result.constitution_rarity.subtype} · 속성 ${result.constitution_rarity.attribute}`,
        `효과: ${result.constitution_rarity.mechanical_effect}`
      );
    }
    if (result.yin_yang_tendency) {
      lines.push(
        `음양 성향: ${result.yin_yang_tendency.type} · ${result.yin_yang_tendency.rarity} (D100 ${result.yin_yang_tendency.roll})`,
        `효과: ${result.yin_yang_tendency.mechanical_effect}`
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
    if (result.roll_source === "server_secure_random") {
      lines.push("", "주사위 출처: 서버 보안 난수");
    }
    if (isDraft) {
      lines.push("", `재굴림 사용: ${(characterCreationDraft?.rerolled_fields || []).length}/2`, "확정 전까지 이 초안의 주사위 결과가 계정 세션에 유지됩니다.");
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
    characterDraftStatus.textContent = `재굴림 ${characterCreationDraft.rerolled_fields.length}/2회 사용 · ${characterCreationDraft.background_id}`;
    characterRerollButton.disabled = characterCreationDraft.rerolled_fields.length >= 2;
    characterRerollField.querySelectorAll("option").forEach(option => {
      option.disabled = characterCreationDraft.rerolled_fields.includes(option.value);
    });
    previewResult.textContent = renderCharacterPreview(payload.preview, true);
  }

  characterRerollButton.addEventListener("click", async () => {
    if (!characterCreationDraft) return;
    characterRerollButton.disabled = true;
    characterDraftStatus.textContent = "서버 보안 난수로 재굴림 중...";
    try {
      const response = await fetch("/api/v1/character-creation/draft/reroll", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          field: characterRerollField.value,
          expected_world_tick: characterCreationDraft.created_at_shijin
        })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      displayCharacterCreationDraft(result);
    } catch (error) {
      characterDraftStatus.textContent = `재굴림 실패: ${error.message}`;
      characterRerollButton.disabled = false;
    }
  });

  characterConfirmButton.addEventListener("click", async () => {
    if (!characterCreationDraft) return;
    characterConfirmButton.disabled = true;
    characterDraftStatus.textContent = "저장된 판정 결과로 초기 세계를 구성하고 있습니다...";
    try {
      const response = await fetch("/api/v1/character-creation/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ expected_world_tick: characterCreationDraft.created_at_shijin })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      characterCreationDraft = null;
      playerReadModel = result.player;
      campaignCreateCard.hidden = true;
      document.querySelector(".data-pending").hidden = true;
      const seed = result.world_seed || {};
      accountStatus.textContent = `캐릭터 생성 완료 · NPC ${seed.npc_count || 0}명 · 세력 ${seed.faction_count || 0}개 · 계정별 자동 저장`;
      renderPlayerPanel(0);
    } catch (error) {
      characterDraftStatus.textContent = `캐릭터 확정 실패: ${error.message}`;
      characterConfirmButton.disabled = false;
    }
  });

  const randomRollButton = document.getElementById("random-character-roll");
  randomRollButton.addEventListener("click", async () => {
    const weaponType = String(new FormData(previewForm).get("weapon_type") || "").trim();
    if (!weaponType) {
      previewForm.elements.namedItem("weapon_type").setCustomValidity("무기 종류를 먼저 입력해 주세요.");
      previewForm.elements.namedItem("weapon_type").reportValidity();
      previewForm.elements.namedItem("weapon_type").setCustomValidity("");
      return;
    }
    randomRollButton.disabled = true;
    previewResult.textContent = "서버에서 D100/D1000 판정을 진행하는 중...";
    try {
      const response = await fetch("/api/v1/character/roll-preview/random", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ weapon_type: weaponType, background_id: backgroundSelect.value })
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      const rolls = {
        talent_roll: result.talent.roll,
        STR: result.core_stats.STR.roll,
        AGI: result.core_stats.AGI.roll,
        STA: result.core_stats.STA.roll,
        DUR: result.core_stats.DUR.roll,
        SENSE: result.core_stats.SENSE.roll,
        weapon_affinity_roll: result.weapon_affinity.roll,
        constitution_roll: result.constitution_rarity.roll,
        yin_yang_roll: result.yin_yang_tendency.roll
      };
      Object.entries(rolls).forEach(([name, value]) => {
        previewForm.elements.namedItem(name).value = value;
      });
      previewResult.textContent = renderCharacterPreview(result);
    } catch (error) {
      previewResult.textContent = `주사위 판정 실패: ${error.message}`;
    } finally {
      randomRollButton.disabled = false;
    }
  });

  previewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!previewForm.reportValidity()) return;
    const values = new FormData(previewForm);
    const payload = {
      talent_roll: Number(values.get("talent_roll")),
      core_stat_rolls: {
        STR: Number(values.get("STR")),
        AGI: Number(values.get("AGI")),
        STA: Number(values.get("STA")),
        DUR: Number(values.get("DUR")),
        SENSE: Number(values.get("SENSE"))
      },
      weapon_type: String(values.get("weapon_type")).trim(),
      background_id: backgroundSelect.value || undefined,
      weapon_affinity_roll: Number(values.get("weapon_affinity_roll")),
      constitution_roll: Number(values.get("constitution_roll")),
      yin_yang_roll: Number(values.get("yin_yang_roll"))
    };
    previewResult.textContent = "판정 중...";
    try {
      const response = await fetch("/api/v1/character/roll-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload)
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(typeof result.detail === "string" ? result.detail : JSON.stringify(result.detail));
      }
      previewResult.textContent = renderCharacterPreview(result);
    } catch (error) {
      previewResult.textContent = `판정 실패: ${error.message}`;
    }
  });

  connectApi();
  connectAccount();
})();
