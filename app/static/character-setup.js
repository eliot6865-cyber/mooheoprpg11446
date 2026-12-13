(() => {
  "use strict";

  const waitForLocalEngine = () => {
    if (window.localEngineReady) return window.localEngineReady;
    return new Promise((resolve, reject) => {
      document.addEventListener("local-engine-ready", () => window.localEngineReady.then(resolve, reject), { once: true });
    });
  };
  const card = document.getElementById("starting-background-card");
  const select = document.getElementById("starting-background");
  const details = document.getElementById("starting-background-details");
  if (!card || !select || !details) return;

  const style = document.createElement("style");
  style.textContent = `
    .background-mode { display:flex; flex-wrap:wrap; gap:8px; margin:16px 0 12px; }
    .background-mode button { padding:9px 13px; border:1px solid var(--border); border-radius:7px; background:#111722; color:var(--muted); cursor:pointer; }
    .background-mode button[aria-pressed="true"] { border-color:#8e754e; background:var(--accent-soft); color:#f0d6a8; }
    .background-direct { margin-top:14px; }
    .background-direct[hidden], .background-preset[hidden] { display:none; }
    .background-direct-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
    .background-direct-grid label { display:flex; flex-direction:column; gap:6px; color:var(--muted); font-size:12px; }
    .background-direct-grid input { width:100%; min-height:40px; padding:8px 10px; border:1px solid var(--border); border-radius:7px; background:#111722; color:var(--text); font:inherit; }
    .background-direct-note { margin:12px 0 0; color:#d4b987; font-size:12px; line-height:1.7; }
    .background-direct-result { margin-top:12px; }
    @media(max-width:520px) { .background-direct-grid { grid-template-columns:1fr; } }
  `;
  document.head.append(style);

  const preset = select.closest(".roll-grid");
  const mode = document.createElement("div");
  mode.className = "background-mode";
  mode.setAttribute("aria-label", "시작 배경 설정 방식");
  const presetButton = document.createElement("button");
  const directButton = document.createElement("button");
  presetButton.type = directButton.type = "button";
  presetButton.textContent = "빠른 선택 · 프리셋";
  directButton.textContent = "직접 설정";
  presetButton.setAttribute("aria-pressed", "true");
  directButton.setAttribute("aria-pressed", "false");
  mode.append(presetButton, directButton);
  preset.after(mode);

  const direct = document.createElement("section");
  direct.className = "background-direct";
  direct.hidden = true;
  direct.innerHTML = `
    <p>출신·신분과 소속, 시작 권역·장소를 직접 입력할 수 있습니다. 기존 프리셋을 불러온 뒤 일부 항목만 바꿔도 됩니다.</p>
    <div class="background-direct-grid">
      <label>출신·배경 <input name="origin" maxlength="80" placeholder="예: 몰락한 무관 집안 출신" list="background-origin-options" required></label>
      <label>신분·직업 <input name="occupation" maxlength="80" placeholder="예: 떠돌이 의원" list="background-occupation-options" required></label>
      <label>소속 <input name="faction" maxlength="80" placeholder="예: 무소속 또는 기존 세력명" list="background-faction-options"></label>
      <label>시작 권역 <input name="region" maxlength="80" placeholder="예: 중원·하남" list="background-region-options" required></label>
      <label>시작 지역·장소 <input name="location" maxlength="100" placeholder="예: 낙양" list="background-location-options" required></label>
    </div>
    <datalist id="background-origin-options"></datalist>
    <datalist id="background-occupation-options"></datalist>
    <datalist id="background-faction-options"></datalist>
    <datalist id="background-region-options"></datalist>
    <datalist id="background-location-options"></datalist>
    <p class="background-direct-note">직접 입력은 캐릭터 설정 초안일 뿐, 아직 저장·생성되지 않습니다. 기존 세계관과의 정합성이 확인되지 않은 소속·지명은 확정할 수 없으며, 이 입력으로 새로운 세력이나 장소를 세계관에 추가하지 않습니다.</p>
    <button type="button" class="preview-submit" id="preview-direct-background">직접 설정 미리보기</button>
    <pre class="preview-result background-direct-result" aria-live="polite">직접 입력한 설정이 여기에 표시됩니다.</pre>
  `;
  mode.after(direct);
  const fields = Object.fromEntries(["origin","occupation","faction","region","location"].map(name => [name, direct.querySelector(`[name="${name}"]`)]));
  const result = direct.querySelector(".background-direct-result");
  const labels = {origin:"출신·배경",occupation:"신분·직업",faction:"소속",region:"시작 권역",location:"시작 지역·장소"};
  const valuesOf = item => ({
    origin: item.label,
    occupation: item.occupation,
    faction: item.faction || "무소속",
    region: item.region,
    location: item.location
  });
  let loaded = false;
  function fillFromPreset() {
    const item = Array.from(select.options).find(option => option.value === select.value);
    if (!item) return;
    const data = window.__startingBackgroundData?.find(entry => entry.background_id === item.value);
    if (!data) return;
    const values = valuesOf(data);
    for (const [key, input] of Object.entries(fields)) input.value = values[key] || "";
    loaded = true;
  }
  function populateSuggestions(items) {
    const map = {
      origin: items.map(item => item.label),
      occupation: items.map(item => item.occupation),
      faction: items.map(item => item.faction || "무소속"),
      region: items.map(item => item.region),
      location: items.map(item => item.location)
    };
    for (const [key, values] of Object.entries(map)) {
      const list = direct.querySelector(`#background-${key}-options`);
      [...new Set(values)].forEach(value => {
        const option = document.createElement("option");
        option.value = value;
        list.append(option);
      });
    }
  }
  function setMode(isDirect) {
    preset.hidden = isDirect;
    direct.hidden = !isDirect;
    presetButton.setAttribute("aria-pressed", String(!isDirect));
    directButton.setAttribute("aria-pressed", String(isDirect));
    if (isDirect && !loaded) fillFromPreset();
  }
  presetButton.addEventListener("click", () => setMode(false));
  directButton.addEventListener("click", () => setMode(true));
  select.addEventListener("change", () => { loaded = false; if (!direct.hidden) fillFromPreset(); });
  direct.querySelector("#preview-direct-background").addEventListener("click", () => {
    const missing = Object.entries(fields).filter(([key,input]) => key !== "faction" && !input.value.trim());
    if (missing.length) {
      result.textContent = `필수 입력 누락: ${missing.map(([key]) => labels[key]).join(", ")}`;
      return;
    }
    result.textContent = [
      "캐릭터 시작 설정 · 직접 입력 초안",
      ...Object.entries(fields).map(([key,input]) => `${labels[key]}: ${input.value.trim() || "무소속"}`),
      "",
      "검증 상태: 기존 세계관 정합성 확인 대기",
      "저장 상태: 미저장 · 캐릭터 생성 및 캠페인 변경 없음"
    ].join("\n");
  });

  async function loadPresetSuggestions() {
    try {
      const initialized = await waitForLocalEngine();
      const items = initialized.starting_backgrounds || [];
      window.__startingBackgroundData = items;
      populateSuggestions(items);
      const syncPreset = () => {
        if (!select.options.length || !select.value) return false;
        fillFromPreset();
        return true;
      };
      if (!syncPreset()) {
        const observer = new MutationObserver(() => { if (syncPreset()) observer.disconnect(); });
        observer.observe(select, { childList: true });
      }
    } catch (_error) { result.textContent = "로컬 시작 배경 자료를 불러오지 못했습니다."; }
  }

  loadPresetSuggestions();
})();