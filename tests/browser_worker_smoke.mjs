import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFile, rm, symlink, writeFile } from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import net from "node:net";

const packageDirectory = process.env.PLAYWRIGHT_PACKAGE_DIR;
if (!packageDirectory) throw new Error("PLAYWRIGHT_PACKAGE_DIR is required");
const { chromium, webkit } = await import(pathToFileURL(path.join(packageDirectory, "index.mjs")).href);
const browserEngine = process.env.PLAYWRIGHT_BROWSER_ENGINE || "chromium";
const browserType = browserEngine === "webkit" ? webkit : browserEngine === "chromium" ? chromium : null;
if (!browserType) throw new Error("PLAYWRIGHT_BROWSER_ENGINE must be chromium or webkit");

async function reservePort() {
  const server = net.createServer();
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const port = server.address().port;
  await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
  return port;
}

const port = await reservePort();
const fixtureName = "__local_worker_smoke__.html";
const fixturePath = path.resolve("dist/static", fixtureName);
const projectSubpath = path.resolve("dist/mooheoprpg11446");
const appSourceText = await readFile(path.resolve("app/static/app.js"), "utf8");
const workerSourceText = await readFile(path.resolve("app/static/engine-worker.js"), "utf8");
const gmAiClientText = await readFile(path.resolve("app/static/gm-ai-client.js"), "utf8");
const gmAiLocalText = await readFile(path.resolve("app/static/gm-ai-local.js"), "utf8");
const gmAiConfigText = await readFile(path.resolve("app/static/gm-ai-config.js"), "utf8");
if (!appSourceText.includes("window.WuxiaGmAI.turn") || !appSourceText.includes("자유 서술 · NPC 대화")) {
  throw new Error("The in-game free-form AI GM conversation UI is not connected");
}
if (appSourceText.includes("engine_result: actionResult")) {
  throw new Error("The GM handback must not expose raw engine action results or hidden GameState");
}
if (!appSourceText.includes("buildAiPublicState") || !appSourceText.includes("player_visible_state_after_action: playerReadModel")) {
  throw new Error("The AI GM must receive only the player-facing read model");
}
if (!gmAiClientText.includes("/api/gm/turn") || !gmAiConfigText.includes("WUXIA_GM_AI_ENDPOINT")
    || !gmAiLocalText.includes("Qwen3.5-0.8B-q4f16_1-MLC") || !gmAiLocalText.includes("navigator.gpu")) {
  throw new Error("The cloud/local AI provider clients or endpoint configuration are missing");
}
if (!appSourceText.includes("AI GM 자동 서술") || appSourceText.includes("ChatGPT GM 연동")) {
  throw new Error("The player UI must use automatic AI narration without the manual ChatGPT bridge");
}
if (!appSourceText.includes("currentPanelIndex === 0 && aiConfigured")
    || !appSourceText.includes("기기 내 AI GM이 기본으로 작동합니다")) {
  throw new Error("A local-only setup must automatically generate the opening scene with the device AI GM");
}
if (/api[_-]?key|bearer\s+[A-Za-z0-9_-]{16,}/i.test(gmAiConfigText + gmAiClientText)) {
  throw new Error("An AI credential must never be placed in browser configuration");
}
// Public Wikimedia Commons image lookup is an explicitly approved, optional client-side asset source; internal game state remains local-only.
if (appSourceText.includes("/api/v1/") || appSourceText.includes("/auth/kakao/")) {
  throw new Error("Local player UI still contains a server API or account network dependency");
}
const directUiActions = [...appSourceText.matchAll(/runAction\("([^"]+)"/g)].map(match => match[1]);
const combatUiActions = [...appSourceText.matchAll(/wireCombatForm\("[^"]+", "([^"]+)"/g)].map(match => match[1]);
const opportunityUiActions = [...appSourceText.matchAll(/"(opportunity_(?:acquire|discover))"/g)].map(match => match[1]);
const travelUiActions = [...appSourceText.matchAll(/submitPlayerTravel\("(travel_start|travel_stop)"/g)].map(match => match[1]);
const missingUiActions = [...new Set([...directUiActions, ...combatUiActions, ...opportunityUiActions, ...travelUiActions])]
  .filter(action => !workerSourceText.includes('action == "' + action + '"'));
if (missingUiActions.length) throw new Error("UI actions are not implemented by the local Worker: " + missingUiActions.join(", "));
const payloadSchemaMatch = appSourceText.match(/const payloadSchemas = \{([\s\S]*?)\n    \};/);
if (!payloadSchemaMatch) throw new Error("ChatGPT GM action payload schemas were not found");
const gmActions = [...payloadSchemaMatch[1].matchAll(/^\s{6}([a-z_]+): \{/gm)].map(match => match[1]).sort();
const workerActions = [...workerSourceText.matchAll(/if action == "([^"]+)"/g)]
  .map(match => match[1])
  .filter(action => !["initialize", "snapshot", "read_player_view", "market_quote", "barter_compare",
    "preview_character_rolls", "random_character_roll_preview", "preview_character_creation_draft",
    "read_character_creation_draft", "create_draft", "reroll", "confirm", "export_save", "import_save"].includes(action))
  .sort();
if (JSON.stringify(gmActions) !== JSON.stringify(workerActions)) {
  throw new Error("ChatGPT GM payload schemas do not exactly match player Worker actions");
}
const panelMapMatch = appSourceText.match(/const playerPanelData = \{([\s\S]*?)\n  \};/);
if (!panelMapMatch) throw new Error("Existing 29-panel read binding map was not found");
const localPanelBindings = [...panelMapMatch[1].matchAll(/^\s*(\d+): \["([^"]+)",/gm)]
  .map(match => ({ index: Number(match[1]), path: match[2] }))
  .filter(binding => binding.index !== 16);
if (localPanelBindings.length !== 27) throw new Error("Expected 27 data-bound panels; save and help panels use dedicated views");
const fixture = `<!doctype html>
<meta charset="utf-8">
<title>Local worker smoke</title>
<body>
<script type="module">
  import { LocalGameEngine } from "./local-engine.mjs";
  import { encodeLocalSave } from "./local-save.mjs";
  import { LocalSaveStore } from "./local-save-store.mjs";
  const report = (status, details = {}) => {
    window.__workerSmoke = { status, ...details };
    document.body.dataset.status = status;
  };
  let engine;
  let stage = "initial_initialize";
  try {
    engine = new LocalGameEngine();
    const initialized = await engine.initialize();
    if (!initialized.starting_backgrounds?.length) throw new Error("No canonical starting backgrounds loaded");
    const background = initialized.starting_backgrounds.find(item => item.background_id === "escort_guard") || initialized.starting_backgrounds[0];
    const tick = initialized.snapshot.state.world_tick_shijin;
    const draft = await engine.createDraft({
      background_id: background.background_id,
      name: "브라우저 Worker 검증인",
      age: 20,
      gender: "남성",
      expected_world_tick: tick
    });
    if (!draft.state.character_creation_draft) throw new Error("Character draft was not created");
    const storedDraft = await engine.readCharacterCreationDraft();
    const draftPreview = await engine.previewCharacterCreationDraft();
    if (draftPreview?.draft?.draft_id !== storedDraft.draft_id || draftPreview.preview?.preview_only !== true || draftPreview.preview?.committed !== false) {
      throw new Error("Canonical character creation preview was not exposed by the local worker");
    }
    const previewStats = Object.keys(draftPreview.preview.core_stats || {}).sort().join(",");
    if (previewStats !== "AGI,DUR,SENSE,STA,STR") throw new Error("Local character preview is missing canonical core stats");
    const randomPreview = await engine.randomCharacterRollPreview(background.weapon_type, background.background_id);
    if (!randomPreview.preview_only || randomPreview.talent?.roll < 1 || randomPreview.talent?.roll > 100) {
      throw new Error("Local random character preview did not produce canonical rolls");
    }
    if (randomPreview.weapon_affinities?.length !== 12 || new Set(randomPreview.weapon_affinities.map(item => item.weapon_type)).size !== 12) {
      throw new Error("Local random preview did not roll all twelve weapon families independently");
    }
    const manualPreview = await engine.previewCharacterRolls({
      talent_roll: 50, core_stat_rolls: { STR: 50, AGI: 50, STA: 50, DUR: 50, SENSE: 50 },
      weapon_type: background.weapon_type, background_id: background.background_id,
      weapon_affinity_roll: 50, constitution_roll: 500, yin_yang_roll: 50
    });
    if (!manualPreview.preview_only || manualPreview.weapon_affinity?.roll !== 50) {
      throw new Error("Local manual character preview did not use canonical rules");
    }
    if (storedDraft?.draft_id !== draft.state.character_creation_draft.draft_id) {
      throw new Error("Local draft reader did not return the active character draft");
    }
    stage = "draft_resume_initialize";
    engine.terminate();
    engine = new LocalGameEngine();
    const resumedDraft = await engine.initialize();
    if (!resumedDraft.resumed || resumedDraft.snapshot.state.character_creation_draft?.draft_id !== storedDraft.draft_id) {
      throw new Error("Character creation draft did not resume from local IndexedDB after worker restart");
    }
    const confirmed = await engine.confirm(resumedDraft.snapshot.state.world_tick_shijin);
    if (confirmed.state.player?.name !== "브라우저 Worker 검증인") throw new Error("Canonical campaign was not initialized");
    const playerReadModel = await engine.readPlayerView();
    if (playerReadModel.character_sheet?.identity?.name !== "브라우저 Worker 검증인") throw new Error("Local player read model did not expose the confirmed character");
    const requiredReadModelKeys = [
      "player_death", "dashboard", "character_sheet", "inventory", "economy",
      "quest_board", "quest_journal", "relationships", "character_codex",
      "faction_codex", "family_history", "known_information", "messages",
      "player_schedule", "public_rumors", "opportunity_journal", "combat_history",
      "combat_preparation", "reputation_history", "crafting_research_history",
      "chronicle", "player_travel", "travel_destinations", "direct_travel_destinations"
    ];
    const missingReadModelKeys = requiredReadModelKeys.filter(key => !Object.prototype.hasOwnProperty.call(playerReadModel, key));
    if (missingReadModelKeys.length) throw new Error("Local read model is missing canonical player fields: " + missingReadModelKeys.join(", "));
    if (!playerReadModel.dashboard || !playerReadModel.inventory || !playerReadModel.economy) throw new Error("Local read model omitted required panel data");
    const panelBindings = ${JSON.stringify(localPanelBindings)};
    const unresolvedPanelBindings = panelBindings.filter(({ path: bindingPath }) => {
      let value = playerReadModel;
      for (const key of bindingPath.split(".")) {
        if (value === null || value === undefined || !Object.prototype.hasOwnProperty.call(value, key)) return true;
        value = value[key];
      }
      return false;
    });
    if (unresolvedPanelBindings.length) throw new Error("Existing panels reference missing local read data: " + unresolvedPanelBindings.map(item => item.index + ":" + item.path).join(", "));
    const marketQuote = await engine.marketQuote({ base_price_wen: 100, supply_index: 50, demand_index: 50, regional_price_index_percent: 100 });
    if (marketQuote.quote_wen !== 100 || marketQuote.reference_only !== true) throw new Error("Local market quote did not use canonical economy calculation");
    const barterQuote = await engine.barterCompare({ offered_values_wen: [80, 40], requested_values_wen: [100] });
    if (barterQuote.offered_minus_requested_wen !== 20 || barterQuote.reference_only !== true) throw new Error("Local barter comparison did not use canonical economy calculation");
    const recovery = await engine.runAction("recover", { activity: "rest", elapsed_shijin: 1, expected_world_tick: playerReadModel.dashboard.world_clock.tick });
    if (!recovery.recovered || recovery.player.dashboard.world_clock.tick !== playerReadModel.dashboard.world_clock.tick + 1) throw new Error("Local recovery action did not advance the canonical world clock exactly once");
    const persistedRecovery = await engine.readPlayerView();
    if (persistedRecovery.dashboard.world_clock.tick !== recovery.player.dashboard.world_clock.tick) throw new Error("Local player action was not reflected in the read model after persistence");

    const saveText = await engine.exportSave();
    const imported = await engine.importSave(saveText);
    if (imported.state.player?.name !== "브라우저 Worker 검증인") {
      throw new Error("Valid save file did not round-trip");
    }
    const tampered = JSON.parse(saveText);
    tampered.record.state.player.name = "변조된 이름";
    let tamperRejected = false;
    try { await engine.importSave(JSON.stringify(tampered)); }
    catch (_error) { tamperRejected = true; }
    if (!tamperRejected) throw new Error("Tampered save was accepted");
    const incompatibleRecord = JSON.parse(saveText).record;
    const incompatibleMetadata = {
      ...engine.metadata,
      rules_hash: "sha256:" + "b".repeat(64),
    };
    incompatibleRecord.rules_hash = incompatibleMetadata.rules_hash;
    const incompatibleSave = await encodeLocalSave(incompatibleRecord, incompatibleMetadata);
    let canonicalMismatchRejected = false;
    let canonicalMismatchArchiveKey = null;
    try { await engine.importSave(incompatibleSave); }
    catch (error) {
      canonicalMismatchRejected = /different canonical rules or world data/.test(error.message);
      canonicalMismatchArchiveKey = error.archiveKey || null;
    }
    if (!canonicalMismatchRejected) throw new Error("Save from different canonical rules was not rejected with the expected reason");
    if (!canonicalMismatchArchiveKey) throw new Error("Incompatible imported save was not archived for later recovery");
    if (await engine.saveStore.readArchive(canonicalMismatchArchiveKey) !== incompatibleSave) {
      throw new Error("Incompatible imported save was not preserved byte-for-byte");
    }
    if (!(await engine.saveStore.listArchives()).some(item => item.key === canonicalMismatchArchiveKey)) {
      throw new Error("Incompatible imported save archive was not listed for export");
    }
    const beforeRestart = await engine.snapshot();
    if (beforeRestart.state.player?.name !== "브라우저 Worker 검증인") {
      throw new Error("Rejected import changed the active session");
    }
    if (await engine.saveStore.load() !== saveText) {
      throw new Error("Rejected canonical-version import overwrote the existing local save");
    }
    const archiveStore = new LocalSaveStore({ databaseName: "wuxia-save-archive-smoke-" + crypto.randomUUID() });
    const staleRecord = JSON.parse(saveText).record;
    const staleMetadata = { ...engine.metadata, rules_hash: "sha256:" + "c".repeat(64) };
    staleRecord.rules_hash = staleMetadata.rules_hash;
    const staleSaveText = await encodeLocalSave(staleRecord, staleMetadata);
    await archiveStore.open();
    await archiveStore.write(staleSaveText);
    const recoveryEngine = new LocalGameEngine({ saveStore: archiveStore });
    try {
      const recovered = await recoveryEngine.initialize();
      if (recovered.resumed || recovered.saveRecovery?.archived !== true) {
        throw new Error("Incompatible existing local save was not safely archived");
      }
      const activeAfterRecovery = await archiveStore.load();
      if (!activeAfterRecovery || activeAfterRecovery === staleSaveText) {
        throw new Error("Canonical mismatch recovery did not establish a current active save");
      }
      const archiveDb = await archiveStore.open();
      const archiveRows = await new Promise((resolve, reject) => {
        const request = archiveDb.transaction("save_records", "readonly").objectStore("save_records").getAll();
        request.onsuccess = () => resolve(request.result || []);
        request.onerror = () => reject(request.error);
      });
      if (!archiveRows.some(row => row.key === recovered.saveRecovery.archivedKey && row.contents === staleSaveText)) {
        throw new Error("Original incompatible save was not preserved byte-for-byte in the archive");
      }
    } finally {
      recoveryEngine.terminate();
    }
    stage = "final_save_resume_initialize";
    engine.terminate();
    await new Promise(resolve => setTimeout(resolve, 50));
    engine = new LocalGameEngine();
    const resumed = await engine.initialize();
    if (!resumed.resumed || resumed.snapshot.state.player?.name !== "브라우저 Worker 검증인") {
      throw new Error("IndexedDB save did not restore in a fresh Worker");
    }
    report("passed", {
      resumed: resumed.resumed,
      background: background.background_id,
      worldTick: resumed.snapshot.state.world_tick_shijin,
      tamperRejected,
      playerName: resumed.snapshot.state.player.name
    });
  } catch (error) {
    report("failed", { stage, error: error?.stack || String(error) });
  } finally {
    engine?.terminate();
  }
</script>
</body>`;
let browser;
let server;
try {
  await writeFile(fixturePath, fixture, { flag: "wx" });
  await symlink(".", projectSubpath, "dir");
  server = spawn("python3", ["-m", "http.server", String(port), "--bind", "127.0.0.1"], {
    cwd: path.resolve("dist"),
    stdio: "ignore"
  });
  const baseUrl = `http://127.0.0.1:${port}`;
  let ready = false;
  for (let attempt = 0; attempt < 100; attempt += 1) {
    try {
      const response = await fetch(baseUrl);
      if (response.ok) { ready = true; break; }
    } catch (_error) {}
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  assert.equal(ready, true, "Static test server did not start");
  browser = await browserType.launch({ headless: true });
  const browserContext = await browser.newContext({ acceptDownloads: true });
  // Supply deterministic openly licensed portrait results so the browser test
  // verifies the real rendering/cache path without depending on external search uptime.
  await browserContext.route("https://api.openverse.org/v1/images/**", async route => {
    const requestUrl = new URL(route.request().url());
    const query = requestUrl.searchParams.get("q") || "";
    const kind = /adult woman|\\bfemale\\b|\\bwoman\\b|portrait/i.test(query)
      ? (/elderly martial arts master/i.test(query) ? "elder"
        : /adult woman|\\bfemale\\b|\\bwoman\\b/i.test(query) ? "female" : "male")
      : "scene";
    const title = kind === "female"
      ? "Chinese wuxia webtoon elegant adult woman portrait manhua illustration"
      : kind === "elder"
        ? "Chinese wuxia manhua elderly martial arts master portrait hand drawn illustration"
        : kind === "male"
          ? "Chinese wuxia webtoon calm mature adult male portrait manhua illustration"
          : query + " Chinese wuxia manhua webtoon hand drawn illustrated 2D game background art";
    await route.fulfill({ json: { results: [{
      title, thumbnail: `https://assets.example.test/${kind}-portrait.png`,
      foreign_landing_url: `https://images.example.test/source/${kind}`,
      detail_url: `https://images.example.test/detail/${kind}`,
      license: "by", license_version: "4.0",
      license_url: "https://creativecommons.org/licenses/by/4.0/",
      creator: "Browser smoke fixture", width: 1600, height: 1000, mature: false, tags: []
    }] } });
  });
  await browserContext.route("https://assets.example.test/**", route => route.fulfill({
    status: 200, contentType: "image/png",
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lWQAAAAASUVORK5CYII=", "base64")
  }));
  let page = await browserContext.newPage();
  const pageErrors = [];
  const localApiRequests = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  page.on("request", request => {
    if (/\/api\/v1\/|\/auth\/kakao\//.test(request.url())) localApiRequests.push(request.url());
  });
  await page.goto(`${baseUrl}/static/${fixtureName}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    () => window.__workerSmoke?.status === "passed" || window.__workerSmoke?.status === "failed",
    null,
    { timeout: 240_000 }
  );
  const result = await page.evaluate(() => window.__workerSmoke);
  assert.equal(result.status, "passed", result.error || "Browser Worker smoke failed");
  assert.deepEqual(pageErrors, [], "Browser page raised an uncaught error");

  // Mock the approved cloud-first provider so the real UI test verifies
  // automatic opening narration without depending on a deployed account endpoint.
  // Keep the mocked GM provider same-origin: WebKit rejects browser-context
  // interception of a synthetic cross-origin preflight even when CORS headers
  // are present, while this smoke test is validating the real UI request contract.
  const gmMockEndpoint = baseUrl;
  await writeFile(path.resolve("dist/static/gm-ai-config.js"),
    `window.WUXIA_GM_AI_ENDPOINT = ${JSON.stringify(gmMockEndpoint)};\n`);
  await browserContext.route(`${gmMockEndpoint}/api/gm/turn`, async route => {
    const corsHeaders = {
      // The mock is credential-free, so a wildcard origin is valid and avoids
      // WebKit-specific failures when the intercepted preflight omits Origin.
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "POST, OPTIONS",
      "access-control-allow-headers": "content-type",
      "access-control-allow-private-network": "true",
      "access-control-max-age": "86400",
      "access-control-expose-headers": "*"
    };
    if (route.request().method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers: corsHeaders, body: "" });
      return;
    }
    const payload = JSON.parse(route.request().postData() || "{}");
    assert.equal(payload.mode, "turn", "Opening narration did not use the existing GM turn contract");
    assert.match(payload.player_input || "", /첫 GM 서술/, "Opening narration request did not ask the GM to describe the scene");
    assert.ok(payload.player_visible_state?.dashboard, "Opening narration did not receive the player-visible read model");
    await route.fulfill({
      status: 200,
      headers: { ...corsHeaders, "content-type": "application/json" },
      body: JSON.stringify({
        kind: "dialogue",
        narration: "해가 기울 무렵, 객잔 앞 주막길에는 길손들의 발걸음이 이어집니다.",
        continuity_summary: "플레이어가 현재 장면에 막 들어섰다."
      })
    });
  });
  // Open the real game UI in the same browser context after closing the test page.
  await page.close();
  page = await browserContext.newPage();
  page.on("pageerror", error => pageErrors.push(error.message));
  const uiConsoleErrors = [];
  const uiFailedRequests = [];
  page.on("console", message => { if (message.type() === "error") uiConsoleErrors.push(message.text()); });
  page.on("requestfailed", request => uiFailedRequests.push({ url: request.url(), error: request.failure()?.errorText || "request failed" }));
  page.on("request", request => {
    if (/\/api\/v1\/|\/auth\/kakao\//.test(request.url())) localApiRequests.push(request.url());
  });
  await page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
  try {
    await page.waitForFunction(() => Boolean(window.localEngineReady && window.localGameEngine), null, { timeout: 60_000 });
    // The product deliberately asks before resuming a saved character; simulate that player choice.
    await page.locator("#title-resume-save").waitFor({ state: "visible", timeout: 60_000 });
    await page.locator("#title-resume-save").click();
    await page.waitForFunction(() => {
      const panel = document.querySelector("#player-data-panel");
      return panel && !panel.hidden && document.querySelectorAll("#panel-navigation .panel-link").length === 29;
    }, null, { timeout: 60_000 });
  } catch (error) {
    const diagnostics = await page.evaluate(() => ({
      url: location.href,
      readyState: document.readyState,
      title: document.title,
      enginePresent: Boolean(window.localGameEngine),
      engineReadyPresent: Boolean(window.localEngineReady),
      engineError: window.localEngineError?.stack || String(window.localEngineError || ""),
      accountStatus: document.querySelector("#account-status")?.textContent || "",
      connectionStatus: document.querySelector(".connection-state")?.textContent || "",
      playerPanelHidden: document.querySelector("#player-data-panel")?.hidden ?? null,
      navigationCount: document.querySelectorAll("#panel-navigation .panel-link").length,
      bootstrapScripts: [...document.scripts].map(script => script.src).filter(Boolean)
    }));
    throw new Error("Real UI startup failed: " + JSON.stringify({ diagnostics, pageErrors, uiConsoleErrors, uiFailedRequests }) + " :: " + error.message);
  }
  const uiRestored = await page.evaluate(async () => {
    const snapshot = await window.localGameEngine.snapshot();
    return {
      panelCount: document.querySelectorAll("#panel-navigation .panel-link").length,
      playerName: snapshot.state.player?.name,
      worldTick: snapshot.state.world_tick_shijin,
      status: document.querySelector("#account-status")?.textContent || ""
    };
  });
  assert.equal(uiRestored.panelCount, 29, "Real local UI did not render all 29 panels");
  assert.equal(uiRestored.playerName, result.playerName, "Real UI did not restore the local player");
  assert.equal(uiRestored.worldTick, result.worldTick, "Real UI changed the saved world tick during startup");

  await page.locator("#gm-ai-bridge .preview-result").getByText(
    "해가 기울 무렵, 객잔 앞 주막길에는 길손들의 발걸음이 이어집니다."
  ).waitFor({ state: "visible", timeout: 10_000 });
  const dashboardView = await page.evaluate(async () => {
    const view = await window.localGameEngine.readPlayerView();
    const content = document.querySelector("#player-data-content");
    return {
      location: view.character_sheet?.identity?.location,
      hp: view.character_sheet?.cultivation?.hp,
      maxHp: view.character_sheet?.cultivation?.max_hp,
      sceneTitle: content.querySelector(".game-scene-title")?.textContent,
      playerName: content.querySelector(".game-character-name")?.textContent,
      resourceCards: content.querySelectorAll(".game-resource").length,
      statCards: content.querySelectorAll(".game-stat").length,
      actionCards: content.querySelectorAll(".game-shortcut").length,
      hpBarWidth: content.querySelector(".game-resource-hp .game-resource-fill")?.style.width,
      gridDisplay: getComputedStyle(content).display
    };
  });
  const expectedLocation = typeof dashboardView.location === "string"
    ? dashboardView.location
    : dashboardView.location?.label || dashboardView.location?.location_name || dashboardView.location?.location_id || "위치 정보 없음";
  assert.equal(dashboardView.sceneTitle, expectedLocation, "Gameplay scene did not show the canonical player location");
  assert.equal(dashboardView.playerName, uiRestored.playerName, "Gameplay dashboard did not show the restored character");
  assert.equal(dashboardView.resourceCards, 2, "Gameplay dashboard did not render HP and MP resource cards");
  assert.equal(dashboardView.statCards, 5, "Gameplay dashboard did not render the five canonical core stats");
  assert.equal(dashboardView.actionCards, 0, "The home scene must not be cluttered with a duplicate menu of panel shortcuts");
  assert.equal(dashboardView.gridDisplay, "grid", "Gameplay dashboard layout stylesheet was not applied");
  assert.equal(await page.locator("#player-data-content .game-world-section").count(), 0,
    "The home scene must not reveal world rumors or quest-board entries before in-world discovery");
  const worldCardText = await page.locator(".game-world-card").allTextContents();
  assert.equal(worldCardText.some(value => /(?:의뢰|퀘스트|물품|인물)?\\s*ID\\s*:\\s*[0-9a-f]{8}-[0-9a-f-]{27,}/i.test(value)), false,
    "Player-facing nearby NPC, rumor, or quest cards exposed an internal UUID");
  assert.equal(await page.locator(".game-world-card-detail").evaluateAll(nodes =>
    nodes.some(node => node.textContent?.trim() === node.parentElement?.querySelector(".game-world-card-title")?.textContent?.trim())
  ), false, "Player-facing world cards repeated the title as their detail");
  if (Number.isFinite(dashboardView.hp) && Number.isFinite(dashboardView.maxHp) && dashboardView.maxHp > 0) {
    assert.equal(dashboardView.hpBarWidth, Math.max(0, Math.min(100, dashboardView.hp / dashboardView.maxHp * 100)) + "%",
      "HP bar did not reflect the canonical current/max HP values");
  }
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileColumns = await page.locator("#player-data-content").evaluate(element => getComputedStyle(element).gridTemplateColumns.split(" ").length);
  assert.equal(mobileColumns, 1, "Gameplay dashboard did not collapse to one column on a mobile viewport");
  const viewportLayout = await page.evaluate(() => ({
    documentHeight: document.documentElement.scrollHeight,
    viewportHeight: window.innerHeight,
    bodyOverflow: getComputedStyle(document.body).overflow,
    mainHeight: document.querySelector("#main-content").getBoundingClientRect().height,
    mainScrollHeight: document.querySelector("#main-content").scrollHeight,
    mainClientHeight: document.querySelector("#main-content").clientHeight,
    gmInputVisible: (() => { const rect = document.querySelector("#gm-ai-bridge .gm-ai-chat textarea")?.getBoundingClientRect(); return Boolean(rect && rect.height > 0 && rect.top >= 0 && rect.bottom <= window.innerHeight); })(),
    secondaryCardsHidden: [".game-character-card", ".game-ability-card", ".game-summary-grid"].every(selector => getComputedStyle(document.querySelector("#player-data-content " + selector)).display === "none")
  }));
  assert.ok(viewportLayout.documentHeight <= viewportLayout.viewportHeight + 1,
    "The mobile game shell must stay within the device viewport instead of creating an endless page scroll");
  assert.equal(viewportLayout.bodyOverflow, "hidden", "The mobile game shell must contain scrolling inside the play surface");
  assert.ok(viewportLayout.mainScrollHeight <= viewportLayout.mainClientHeight + 1, "The mobile home gameplay screen must fit the viewport without scrolling the whole page content");
  assert.equal(viewportLayout.gmInputVisible, true, "The free-form GM input must remain visible within the mobile viewport");
  assert.equal(viewportLayout.secondaryCardsHidden, true, "Secondary character/status cards must stay in their existing detail panels on mobile home.");
  if (await page.locator("#menu-toggle").getAttribute("aria-expanded") === "true") await page.locator("#menu-toggle").click();
  const mainTopBeforeMenu = await page.locator("#main-content").evaluate(element => element.getBoundingClientRect().top);
  await page.locator("#menu-toggle").click();
  await page.locator("#menu-drawer-close").waitFor({state:"visible"});
  const mainTopWithMenu = await page.locator("#main-content").evaluate(element => element.getBoundingClientRect().top);
  assert.equal(mainTopWithMenu, mainTopBeforeMenu, "The mobile menu must overlay the play surface instead of pushing it down");
  await page.locator("#menu-drawer-close").click();
  assert.equal(await page.locator("#game-sidebar").isVisible(), false, "Mobile drawer close control did not close the menu");

  // Verify the same viewport-contained shell on a non-home one of the 29 panels.
  await page.locator("#menu-toggle").click();
  await page.locator("#panel-navigation").getByRole("button", { name: "지도·이동", exact: true }).click();
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "지도·이동");
  const detailPanelLayout = await page.evaluate(() => {
    const panel = document.querySelector("#player-data-panel");
    const main = document.querySelector("#main-content");
    return {
      documentHeight: document.documentElement.scrollHeight,
      viewportHeight: window.innerHeight,
      bodyOverflow: getComputedStyle(document.body).overflow,
      mainScrollHeight: main.scrollHeight,
      mainClientHeight: main.clientHeight,
      panelHeight: panel.getBoundingClientRect().height,
      panelClientHeight: panel.clientHeight,
      panelScrollHeight: panel.scrollHeight,
      panelOverflowY: getComputedStyle(panel).overflowY
    };
  });
  assert.ok(detailPanelLayout.documentHeight <= detailPanelLayout.viewportHeight + 1,
    "A detail panel must not expand the document beyond the mobile viewport");
  assert.equal(detailPanelLayout.bodyOverflow, "hidden",
    "Detail panels must keep the body fixed while their own content scrolls");
  assert.ok(detailPanelLayout.mainScrollHeight <= detailPanelLayout.mainClientHeight + 1,
    "Detail panel content must not create page-level scrolling");
  assert.equal(detailPanelLayout.panelOverflowY, "auto",
    "The selected detail panel must own its vertical scrolling");

  await page.setViewportSize({ width: 1280, height: 900 });
  // The drawer was deliberately closed above to verify the mobile close control.
  // Reopen it before interacting with desktop navigation items.
  if (await page.locator("#game-sidebar").isHidden()) await page.locator("#menu-toggle").click();
  await page.locator("#game-sidebar").waitFor({state:"visible"});

  // Verify that menu labels always open their own canonical panels, regardless of grouped DOM order.
  await page.locator("#panel-navigation").getByRole("button", { name: "지도·이동", exact: true }).click();
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "지도·이동");
  assert.equal(await page.locator("#panel-number").textContent(), "PANEL 20 / 29");
  assert.equal(await page.locator("#player-travel-controls").isVisible(), true,
    "지도·이동 did not open the player travel controls");
  assert.equal(await page.locator("#player-data-content .readable-value").filter({hasText:/^—$/}).count(), 0,
    "Player-facing data panels must omit unavailable values instead of filling the screen with dash placeholders");

  // Exercise the real player travel form against a destination exposed by the canonical read model.
  const travelChoice = await page.evaluate(async () => {
    const snapshot = await window.localGameEngine.snapshot();
    const view = await window.localGameEngine.readPlayerView();
    const originId = snapshot.state.player?.location?.location_id || snapshot.state.player?.location?.place;
    const directRoutes = snapshot.state.travel_routes
      .filter(route => route.origin_location_id === originId)
      .sort((left, right) => {
        const leftDuration = left.segments.reduce((total, segment) => total + segment.travel_time_shijin, 0);
        const rightDuration = right.segments.reduce((total, segment) => total + segment.travel_time_shijin, 0);
        return leftDuration - rightDuration || left.destination_location_id.localeCompare(right.destination_location_id);
      });
    return {
      destination: directRoutes[0]?.destination_location_id,
      origin: view.character_sheet?.identity?.location,
      tick: view.dashboard.world_clock.tick
    };
  });
  assert.ok(travelChoice.destination, "The starting location has no canonical directly connected travel destination");
  await page.locator("#player-travel-destination").selectOption(travelChoice.destination);
  await page.locator("#player-travel-form").getByRole("button", { name: "이동 시작" }).click();
  await page.waitForFunction(() => {
    const result = document.querySelector("#player-travel-result")?.textContent || "";
    return result.includes("이동을 시작했습니다")
      && document.querySelector("#player-travel-form button[type='submit']")?.disabled === false;
  }, null, { timeout: 30_000 });
  const startedTravel = await page.evaluate(async () => {
    const snapshot = await window.localGameEngine.snapshot();
    const view = await window.localGameEngine.readPlayerView();
    const active = view.player_travel?.find(item => item.status === "이동중");
    return {
      active,
      playerLocation: snapshot.state.player?.location,
      tick: snapshot.state.world_tick_shijin
    };
  });
  assert.ok(startedTravel.active, "Player travel form did not create an active canonical travel record");
  assert.equal(startedTravel.active.destination_location_id, travelChoice.destination);
  assert.equal(startedTravel.tick, travelChoice.tick, "Starting travel must not advance world time");
  await page.locator("#player-travel-stop").click();
  await page.waitForFunction(() => {
    const result = document.querySelector("#player-travel-result")?.textContent || "";
    return result.includes("이동을 중단했습니다")
      && document.querySelector("#player-travel-stop")?.disabled === false;
  }, null, { timeout: 30_000 });
  const stoppedTravel = await page.evaluate(async () => {
    const view = await window.localGameEngine.readPlayerView();
    return view.player_travel?.at(-1);
  });
  assert.equal(stoppedTravel?.status, "중단", "Player travel stop control did not stop the active canonical travel");

  // Start a second trip and let the canonical world clock carry it all the way to arrival.
  await page.locator("#panel-navigation").getByRole("button", { name: "지도·이동", exact: true }).click();
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "지도·이동");
  const secondTravelTick = await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin);
  await page.locator("#player-travel-destination").selectOption(travelChoice.destination);
  await page.locator("#player-travel-form").getByRole("button", { name: "이동 시작" }).click();
  await page.waitForFunction(() => {
    const result = document.querySelector("#player-travel-result")?.textContent || "";
    return result.includes("이동을 시작했습니다")
      && document.querySelector("#player-travel-form button[type='submit']")?.disabled === false;
  }, null, { timeout: 30_000 });
  const inProgressTravel = await page.evaluate(async () => {
    const view = await window.localGameEngine.readPlayerView();
    const active = view.player_travel?.find(item => item.status === "이동중");
    return {
      active,
      duration: active?.segments?.reduce((total, segment) => total + segment.travel_time_shijin, 0) || 0
    };
  });
  assert.ok(inProgressTravel.active, "Second player trip did not become active");
  assert.ok(inProgressTravel.duration > 0, "Canonical travel path did not expose a positive travel duration");

  await page.locator("#panel-navigation").getByRole("button", { name: "시간·일정·생활", exact: true }).click();
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "시간·일정·생활");
  assert.equal(await page.locator("#player-recovery-controls").isVisible(), true,
    "시간·일정·생활 did not open the player recovery controls");

  // A player-facing rest action advances the same authoritative clock that resolves travel.
  const recoveryTickBefore = await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin);
  assert.equal(recoveryTickBefore, secondTravelTick, "Travel start unexpectedly advanced world time");
  await page.locator("#player-recovery-form").locator("select[name='activity']").selectOption("rest");
  await page.locator("#player-recovery-form").locator("input[name='elapsed_shijin']").fill(String(inProgressTravel.duration));
  await page.locator("#player-recovery-form").getByRole("button", { name: "활동 진행 및 회복" }).click();
  await page.waitForFunction((duration) => {
    const result = document.querySelector("#player-recovery-result")?.textContent || "";
    return result.includes(`일반 휴식 ${duration}시진 완료`)
      && document.querySelector("#player-recovery-form button[type='submit']")?.disabled === false;
  }, inProgressTravel.duration, { timeout: 30_000 });
  const recoverySnapshot = await page.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(recoverySnapshot.state.world_tick_shijin, recoveryTickBefore + inProgressTravel.duration,
    "Player recovery action did not advance the authoritative world clock by the selected travel duration");
  const recoveryReadModel = await page.evaluate(() => window.localGameEngine.readPlayerView());
  assert.equal(recoveryReadModel.dashboard.world_clock.tick, recoveryTickBefore + inProgressTravel.duration,
    "Player recovery action did not refresh the authoritative player read model");
  const arrivedTravel = recoveryReadModel.player_travel?.at(-1);
  assert.equal(arrivedTravel?.status, "도착", "World clock did not complete the active player trip");
  assert.equal(arrivedTravel?.elapsed_shijin, inProgressTravel.duration,
    "Player travel arrival did not consume the canonical route duration");
  assert.equal(recoveryReadModel.character_sheet?.identity?.location?.location_id, travelChoice.destination,
    "Player location ID did not update after canonical travel arrival");
  assert.equal(recoveryReadModel.character_sheet?.identity?.location?.place, travelChoice.destination,
    "Player-visible place label did not update after canonical travel arrival");
  await page.locator("#panel-navigation").getByRole("button", { name: "종합 기록·통계", exact: true }).click();
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "종합 기록·통계");
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "종합 기록·통계");
  assert.equal(await page.locator("#panel-number").textContent(), "PANEL 28 / 29");
  assert.equal(await page.locator("#player-travel-controls").isVisible(), false,
    "Travel controls leaked into the chronicle panel");
  await page.locator("#panel-navigation").getByRole("button", { name: "인물 도감", exact: true }).click();
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "인물 도감");
  await page.waitForFunction(() => document.querySelector("#panel-title")?.textContent === "인물 도감");
  // Image rendering and asset-selection checks are deferred to the post-deployment art pass.

  // Verify the automatic cloud/local GM panel without downloading a model in CI.
  await page.locator("#panel-navigation").getByRole("button", { name: "도움말·게임 안내", exact: true }).click();
  await page.waitForFunction(() => Boolean(document.querySelector('[aria-label="AI GM 자동 서술"]')));
  const gmPanel = page.locator('[aria-label="AI GM 자동 서술"]');
  assert.equal(await gmPanel.isVisible(), true, "Automatic AI GM panel is not visible");
  assert.equal(await gmPanel.locator('textarea[aria-label="자유 서술 또는 NPC에게 할 말"]').count(), 1,
    "Free-form narration input is missing");
  assert.equal(await gmPanel.getByRole("button", { name: "AI GM에게 말하기" }).count(), 1,
    "Automatic AI GM submit button is missing");
  assert.equal(await page.locator('textarea[aria-label="ChatGPT에 전달할 GM 컨텍스트"]').count(), 0,
    "Manual ChatGPT context copy UI must be removed");
  assert.equal(await page.locator('textarea[aria-label="ChatGPT 행동 명령 JSON"]').count(), 0,
    "Manual ChatGPT command paste UI must be removed");
  assert.equal(await page.getByRole("button", { name: "현재 게임 상태로 GM 컨텍스트 생성" }).count(), 0,
    "Manual GM context export control must be removed");
  assert.equal(await page.getByRole("button", { name: "명령 검증 후 게임에 적용" }).count(), 0,
    "Manual GM command import control must be removed");
  const gmAvailability = await page.evaluate(() => ({
    endpoint: window.WUXIA_GM_AI_ENDPOINT,
    remoteConfigured: window.WuxiaGmAI.remoteConfigured(),
    localSupported: window.WuxiaGmLocalAI.isSupported(),
    configured: window.WuxiaGmAI.isConfigured()
  }));
  assert.equal(gmAvailability.endpoint, gmMockEndpoint,
    "CI should use only the deterministic mock endpoint, never a deployed Cloudflare endpoint");
  assert.equal(gmAvailability.remoteConfigured, true,
    "The deterministic cloud-provider fixture should be configured for the opening narration test");
  assert.equal(gmAvailability.configured, true,
    "The mocked cloud provider should make the automatic AI GM available regardless of local WebGPU support");
  assert.equal(await gmPanel.getByRole("button", { name: "AI GM에게 말하기" }).isDisabled(), false,
    "AI GM input should be enabled when the deterministic mock provider is configured");
  assert.ok((await gmPanel.getByRole("status").textContent()).length > 0,
    "AI GM panel omitted provider availability guidance");

  // Exercise the actual free-form AI GM loop with a deterministic provider stub:
  // narration -> explicit player approval -> Worker action -> engine result narration.
  const gmTickBefore = await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin);
  await page.evaluate(() => {
    window.__gmSmokeCalls = [];
    window.WuxiaGmAI = {
      isConfigured: () => true,
      remoteConfigured: () => false,
      onLocalProgress: () => {},
      async turn(payload) {
        window.__gmSmokeCalls.push(payload);
        if (payload.mode === "turn") return {
          kind: "action", provider: "device",
          narration: "주변을 살피는 행동을 제안합니다. 승인하면 한 시진이 흐릅니다.",
          continuity_summary: "플레이어가 주변을 살피기로 했다.",
          command: { action: "advance_time", payload: { shijin: 1 } }
        };
        return {
          kind: "resolution", provider: "device",
          narration: "한 시진이 흘렀습니다. 엔진에 기록된 변화만 이어서 서술합니다.",
          continuity_summary: "주변을 살핀 뒤 한 시진이 지났다."
        };
      }
    };
    const panel = document.querySelector('[aria-label="AI GM 자동 서술"] [aria-label="자유 서술 및 NPC 대화 AI GM"]');
    if (!panel) throw new Error("Nested free-form AI GM panel was not found");
    panel.querySelector('textarea[aria-label="자유 서술 또는 NPC에게 할 말"]').disabled = false;
    panel.querySelector('button.preview-submit').disabled = false;
  });
  const gmInput = gmPanel.locator('textarea[aria-label="자유 서술 또는 NPC에게 할 말"]');
  await gmInput.fill("주변을 살피며 한 시진 동안 상황을 지켜본다.");
  await gmPanel.getByRole("button", { name: "AI GM에게 말하기" }).click();
  await gmPanel.getByRole("button", { name: "제안 행동을 엔진에서 검증·실행" }).waitFor({ state: "visible", timeout: 15_000 });
  const tickBeforeApproval = await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin);
  assert.equal(tickBeforeApproval, gmTickBefore, "AI proposal changed game time before player approval");
  const gmTurnPayload = await page.evaluate(() => window.__gmSmokeCalls[0]);
  assert.equal(gmTurnPayload.mode, "turn");
  assert.equal(gmTurnPayload.player_input, "주변을 살피며 한 시진 동안 상황을 지켜본다.");
  assert.ok(gmTurnPayload.player_visible_state?.dashboard, "AI GM did not receive the player-facing read model");
  assert.equal(Object.hasOwn(gmTurnPayload, "engine_result"), false, "A normal narration turn received an engine result");
  const publicContextText = JSON.stringify(gmTurnPayload.player_visible_state);
  assert.equal(publicContextText.includes("information_transmission_plans"), false,
    "Private NPC information-war plans leaked into the AI GM context");
  await gmPanel.getByRole("button", { name: "제안 행동을 엔진에서 검증·실행" }).click();
  await page.waitForFunction(() => window.__gmSmokeCalls?.some(call => call.mode === "resolution"), null, { timeout: 30_000 });
  const gmTickAfterApproval = await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin);
  assert.equal(gmTickAfterApproval, gmTickBefore + 1, "Player-approved AI action did not advance the engine exactly once");
  const gmResolutionPayload = await page.evaluate(() => window.__gmSmokeCalls.find(call => call.mode === "resolution"));
  assert.ok(gmResolutionPayload.engine_result, "Post-action narration did not receive the engine's actual result");
  assert.match(await gmPanel.locator('[role="log"]').textContent(), /한 시진이 흘렀습니다/,
    "AI GM did not narrate the engine-confirmed action result");

  // Direct NPC conversation must use the same free-form GM channel while
  // remaining a dialogue-only response until the engine validates an action.
  await page.evaluate(() => {
    window.__gmDialoguePayload = null;
    window.WuxiaGmAI.turn = async payload => {
      window.__gmDialoguePayload = payload;
      return {
        kind: "dialogue", provider: "device",
        narration: "객잔 주인이 주변을 살피며 장터에서 들은 소문을 조심스레 전합니다.",
        continuity_summary: "플레이어가 객잔 주인에게 장터 소문을 물었다."
      };
    };
  });
  // The smoke test injects a mock provider while the real browser has no configured AI.
  // The first mocked turn re-applies the production disabled state; re-enable the
  // control here to exercise a second turn through the same mocked provider.
  await page.evaluate(() => {
    const panel = document.querySelector('[aria-label="AI GM 자동 서술"] [aria-label="자유 서술 및 NPC 대화 AI GM"]');
    panel.querySelector('button.preview-submit').disabled = false;
  });
  const tickBeforeNpcDialogue = await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin);
  await gmInput.fill("객잔 주인에게 오늘 장터에서 들은 소문이 있는지 묻는다.");
  await gmPanel.getByRole("button", { name: "AI GM에게 말하기" }).click();
  await page.waitForFunction(() => Boolean(window.__gmDialoguePayload), null, { timeout: 15_000 });
  const npcDialoguePayload = await page.evaluate(() => window.__gmDialoguePayload);
  assert.equal(npcDialoguePayload.player_input, "객잔 주인에게 오늘 장터에서 들은 소문이 있는지 묻는다.");
  assert.ok(Array.isArray(npcDialoguePayload.player_visible_state?.nearby_known_npcs),
    "NPC dialogue turn did not receive the player-visible nearby NPC context");
  assert.equal(Object.hasOwn(npcDialoguePayload, "engine_result"), false,
    "Dialogue-only turn unexpectedly received an engine result");
  assert.equal(await page.evaluate(async () => (await window.localGameEngine.snapshot()).state.world_tick_shijin),
    tickBeforeNpcDialogue, "NPC dialogue-only response changed world time without an approved engine action");
  assert.match(await gmPanel.locator('[role="log"]').textContent(), /객잔 주인이 주변을 살피며/,
    "The AI GM did not display its NPC dialogue response");
  assert.equal(await gmPanel.getByRole("button", { name: "제안 행동을 엔진에서 검증·실행" }).isVisible(),
    false, "Dialogue-only response incorrectly exposed an action approval button");

  // A GitHub Pages project site is served below /<repository>/; verify relative
  // asset and Worker URLs from that subpath, not only from the origin root.
  const subpathPage = await browserContext.newPage();
  subpathPage.on("pageerror", error => pageErrors.push(error.message));
  subpathPage.on("request", request => {
    if (/\/api\/v1\/|\/auth\/kakao\//.test(request.url())) localApiRequests.push(request.url());
  });
  await subpathPage.goto(`${baseUrl}/mooheoprpg11446/`, { waitUntil: "domcontentloaded" });
  await subpathPage.waitForFunction(() => Boolean(window.localEngineReady && window.localGameEngine));
  await subpathPage.locator("#title-resume-save").waitFor({ state: "visible", timeout: 60_000 });
  await subpathPage.locator("#title-resume-save").click();
  await subpathPage.waitForFunction(() => {
    const panel = document.querySelector("#player-data-panel");
    return panel && !panel.hidden;
  }, null, { timeout: 60_000 });
  assert.equal(
    await subpathPage.locator("#panel-navigation .panel-link").count(),
    29,
    "Static site failed to initialize under a repository subpath"
  );
  await subpathPage.close();

  // Play the new-character flow in an isolated browser profile: no saved name,
  // no default faction/background, and no campaign creation before explicit confirmation.
  const freshContext = await browser.newContext();
  // Each isolated browser profile needs the same deterministic image network.
  // BrowserContext routes are not inherited by a separately-created context.
  await freshContext.route("https://api.openverse.org/v1/images/**", async route => {
    const requestUrl = new URL(route.request().url());
    const query = requestUrl.searchParams.get("q") || "";
    const kind = /adult woman|\\bfemale\\b|\\bwoman\\b|portrait/i.test(query)
      ? (/elderly martial arts master/i.test(query) ? "elder"
        : /adult woman|\\bfemale\\b|\\bwoman\\b/i.test(query) ? "female" : "male")
      : "scene";
    const title = kind === "female"
      ? "Chinese wuxia webtoon elegant adult woman portrait manhua illustration"
      : kind === "elder"
        ? "Chinese wuxia manhua elderly martial arts master portrait hand drawn illustration"
        : kind === "male"
          ? "Chinese wuxia webtoon calm mature adult male portrait manhua illustration"
          : query + " Chinese wuxia manhua webtoon hand drawn illustrated 2D game background art";
    await route.fulfill({ json: { results: [{
      title, thumbnail: `https://assets.example.test/${kind}-portrait.png`,
      foreign_landing_url: `https://images.example.test/source/${kind}`,
      detail_url: `https://images.example.test/detail/${kind}`,
      license: "by", license_version: "4.0",
      license_url: "https://creativecommons.org/licenses/by/4.0/",
      creator: "Browser smoke fixture", width: 1600, height: 1000, mature: false, tags: []
    }] } });
  });
  await freshContext.route("https://assets.example.test/**", route => route.fulfill({
    status: 200, contentType: "image/png",
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lWQAAAAASUVORK5CYII=", "base64")
  }));
  const freshPage = await freshContext.newPage();
  freshPage.on("pageerror", error => pageErrors.push(error.message));
  await freshPage.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
  await freshPage.waitForFunction(() => Boolean(window.localEngineReady && window.localGameEngine));
  await freshPage.locator("#campaign-create-card").waitFor({ state: "visible", timeout: 60_000 });
  assert.match(await freshPage.locator(".brand h1").textContent(), /풍운강호\s*:\s*장강후랑/,
    "The first-entry title screen did not show the official Korean game title");
  assert.equal(await freshPage.locator(".entry-hero-title-ko").textContent().then(value => value.replace(/\s+/g, " ").trim()), "풍운강호 · 장강후랑",
    "The first-entry hero did not show the official Korean subtitle");
  const entryArtwork = await freshPage.locator("#entry-hero-art").evaluate(img => ({
    complete: img.complete, naturalWidth: img.naturalWidth, naturalHeight: img.naturalHeight
  }));
  assert.ok(entryArtwork.complete && entryArtwork.naturalWidth > 0 && entryArtwork.naturalHeight > 0,
    "The official ink-wash emblem did not load on the first-entry screen");
  await freshPage.setViewportSize({ width: 390, height: 844 });
  const entryMobileLayout = await freshPage.evaluate(() => ({
    viewport: innerWidth, document: document.documentElement.scrollWidth,
    heroColumns: getComputedStyle(document.querySelector(".entry-hero")).gridTemplateColumns.trim().split(/\s+/).length
  }));
  assert.ok(entryMobileLayout.document <= entryMobileLayout.viewport + 1,
    "The first-entry screen overflows horizontally on mobile");
  assert.equal(entryMobileLayout.heroColumns, 1, "The first-entry hero should stack on mobile");
  await freshPage.locator("#title-enter-world").click();
  await freshPage.locator("#wuxia-title-screen").waitFor({ state: "hidden", timeout: 10_000 });
  const mobileCreationScroll = await freshPage.evaluate(() => {
    const main = document.querySelector("#main-content");
    const style = getComputedStyle(main);
    const before = main.scrollTop;
    main.scrollTop = main.scrollHeight;
    const after = main.scrollTop;
    main.scrollTop = 0;
    return {
      viewportHeight: innerHeight,
      mainClientHeight: main.clientHeight,
      mainScrollHeight: main.scrollHeight,
      overflowY: style.overflowY,
      before,
      after
    };
  });
  assert.ok(["auto", "scroll"].includes(mobileCreationScroll.overflowY),
    `Mobile character creation must expose a scrollable main content area: ${JSON.stringify(mobileCreationScroll)}`);
  assert.ok(mobileCreationScroll.mainScrollHeight > mobileCreationScroll.mainClientHeight + 20
    && mobileCreationScroll.after > mobileCreationScroll.before,
    `Mobile character creation must actually scroll to lower controls: ${JSON.stringify(mobileCreationScroll)}`);
  await freshPage.locator("#campaign-create-form input[name='name']").fill("명시적 생성 검증인");
  await freshPage.locator("#campaign-create-form input[name='age']").fill("20");
  await freshPage.locator("#campaign-create-form input[name='gender']").fill("남성");
  const initialCreationState = await freshPage.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(initialCreationState.state.player, null, "A new player was created without an explicit confirmation");
  assert.equal(initialCreationState.state.character_creation_draft, null, "A character draft was created automatically");
  assert.equal(await freshPage.locator("#starting-background").inputValue(), "",
    "A starting background was silently preselected");
  await freshPage.locator("#campaign-create-submit").click();
  assert.match(await freshPage.locator("#campaign-create-result").textContent(), /시작 배경을 먼저 선택/,
    "Character creation did not require an explicit starting background");
  const availableBackgrounds = await freshPage.locator("#starting-background option").evaluateAll(options =>
    options.filter(option => option.value).map(option => option.value));
  assert.ok(availableBackgrounds.length > 1, "The new-character screen did not load multiple starting backgrounds");
  const selectedBackgroundId = availableBackgrounds[1];
  await freshPage.locator("#starting-background").selectOption(selectedBackgroundId);
  await freshPage.locator("#campaign-create-submit").click();
  await freshPage.locator("#character-draft-controls").waitFor({ state: "visible", timeout: 60_000 });
  const explicitDraft = await freshPage.evaluate(() => window.localGameEngine.readCharacterCreationDraft());
  assert.equal(explicitDraft.background_id, selectedBackgroundId,
    "The draft did not preserve the player's selected starting background");
  assert.equal(explicitDraft.name, "명시적 생성 검증인");
  const beforeConfirm = await freshPage.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(beforeConfirm.state.player, null, "The campaign started before the player confirmed the character");
  await freshPage.locator("#character-confirm-button").click();
  await freshPage.waitForFunction(() => {
    const panel = document.querySelector("#player-data-panel");
    return panel && !panel.hidden && document.body.classList.contains("game-active");
  }, null, { timeout: 60_000 });
  const confirmedCreation = await freshPage.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(confirmedCreation.state.player?.name, "명시적 생성 검증인",
    "The confirmed new character did not enter the game");
  assert.equal(await freshPage.locator("#wuxia-title-screen").isHidden(), true,
    "The title screen reappeared immediately after character confirmation");
  await freshPage.reload({ waitUntil: "domcontentloaded" });
  await freshPage.waitForFunction(() => {
    const panel = document.querySelector("#player-data-panel");
    return document.body.classList.contains("game-active") && panel && !panel.hidden;
  }, null, { timeout: 60_000 });
  assert.equal(await freshPage.locator("#wuxia-title-screen").isHidden(), true,
    "A same-tab reload after character creation returned the player to the title screen");
  await freshContext.close();

  // No real-time/offline clock: idle time and a closed tab must not advance the world.
  await page.waitForTimeout(1_500);
  const idleSnapshot = await page.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(idleSnapshot.state.world_tick_shijin, gmTickAfterApproval, "Idle browser time advanced the game world");

  // World time advances only after an explicit player action.
  await page.locator("#advance-world-time").click();
  await page.waitForFunction(async expectedTick => {
    const snapshot = await window.localGameEngine.snapshot();
    return snapshot.state.world_tick_shijin === expectedTick + 1;
  }, gmTickAfterApproval, { timeout: 30_000 });
  const explicitlyAdvanced = await page.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(explicitlyAdvanced.state.world_tick_shijin, gmTickAfterApproval + 1, "Explicit time action did not advance exactly one shijin");
  const postAdvanceSave = await page.evaluate(async () => JSON.parse(await window.localGameEngine.exportSave()));
  const missingItemWeights = postAdvanceSave.record.state.items
    .filter(item => !Object.prototype.hasOwnProperty.call(item, "weight"))
    .map(item => item.item_id);
  assert.deepEqual(missingItemWeights, [], "Pyodide Worker dropped nullable canonical item weights from the save file");
  await page.close();
  await new Promise(resolve => setTimeout(resolve, 1_500));
  page = await browserContext.newPage();
  page.on("pageerror", error => pageErrors.push(error.message));
  page.on("request", request => {
    if (/\/api\/v1\/|\/auth\/kakao\//.test(request.url())) localApiRequests.push(request.url());
  });
  await page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => Boolean(window.localEngineReady && window.localGameEngine));
  await page.locator("#title-resume-save").waitFor({ state: "visible", timeout: 60_000 });
  await page.locator("#title-resume-save").click();
  await page.waitForFunction(() => {
    const panel = document.querySelector("#player-data-panel");
    return Boolean(window.localEngineError) || (panel && !panel.hidden);
  }, null, { timeout: 60_000 });
  const restoreDiagnostics = await page.evaluate(() => ({
    engineError: window.localEngineError?.stack || window.localEngineError?.message || null,
    accountStatus: document.querySelector("#account-status")?.textContent || "",
    playerPanelHidden: document.querySelector("#player-data-panel")?.hidden ?? null,
    pendingText: document.querySelector(".data-pending")?.textContent || ""
  }));
  if (restoreDiagnostics.engineError || restoreDiagnostics.playerPanelHidden) {
    throw new Error("Local game did not restore after closing the tab: " + JSON.stringify({ ...restoreDiagnostics, pageErrors }));
  }
  const afterClosedTab = await page.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(afterClosedTab.state.world_tick_shijin, explicitlyAdvanced.state.world_tick_shijin, "Closing the game advanced the world clock");
  assert.equal(afterClosedTab.state.player?.name, uiRestored.playerName, "Closing the game lost the local player");

  // Visit every existing panel in the real browser so panel-specific rendering
  // paths (including the dedicated save/help views) are exercised, not just counted.
  const panelButtons = page.locator("#panel-navigation .panel-link");
  assert.equal(await panelButtons.count(), 29, "Expected all 29 game panels before navigation");
  for (let panelIndex = 0; panelIndex < 29; panelIndex += 1) {
    const button = panelButtons.nth(panelIndex);
    await button.click();
    assert.equal(await button.getAttribute("aria-pressed"), "true", `Panel ${panelIndex + 1} did not become active`);
    const panelTitle = (await page.locator("#panel-title").textContent())?.trim();
    assert.ok(panelTitle, `Panel ${panelIndex + 1} did not render a title`);

  }

  // Every existing player-action form must appear in its canonical panel.
  // This catches UI panels that render a title but silently omit their action surface.
  const actionPanelContracts = [
    [2, ["#injury-controls"]],
    [3, ["#training-controls"]],
    [5, ["#inventory-transfer-controls"]],
    // Combat controls are intentionally conditional on an active encounter; combat lifecycle
    // is verified by the dedicated combat engine tests rather than an empty-state visibility check.
    [13, ["#quest-accept-controls", "#quest-complete-controls", "#quest-abandon-controls", "#quest-claim-controls"]],
    [17, ["#training-controls"]],
    [18, ["#currency-gift-controls", "#market-quote-tool", "#market-quote-form", "#barter-compare-form"]],
    [19, ["#player-travel-controls"]],
    [21, ["#player-recovery-controls"]],
    [22, ["#combat-controls"]],
    [25, ["#player-opportunity-controls"]],
    [26, ["#information-share-controls"]],
    [27, ["#family-create-controls"]],
    [28, ["#help-panel-controls"]]
  ];
  for (const [panelIndex, selectors] of actionPanelContracts) {
    await page.locator(`#panel-navigation .panel-link[data-panel-index="${panelIndex}"]`).click();
    for (const selector of selectors) {
      assert.equal(await page.locator(selector).isVisible(), true,
        `Panel ${panelIndex + 1} did not expose its existing player action surface: ${selector}`);
    }
  }

  // Check narrow, standard, and wide mobile viewport widths.
  const mobileLayouts = [];
  for (const width of [375, 390, 430]) {
    await page.setViewportSize({ width, height: 844 });
    const layout = await page.evaluate(() => {
      const workspace = document.querySelector(".workspace");
      const navigation = document.querySelector("#panel-navigation");
      const workspaceStyle = getComputedStyle(workspace);
      const workspaceColumns = workspaceStyle.display !== "grid"
        ? 1
        : workspaceStyle.gridTemplateColumns.trim().split(/\s+/).length;
      return {
        viewportWidth: window.innerWidth,
        documentWidth: document.documentElement.scrollWidth,
        rootMetrics: {
          htmlClientWidth: document.documentElement.clientWidth,
          htmlScrollWidth: document.documentElement.scrollWidth,
          bodyClientWidth: document.body.clientWidth,
          bodyScrollWidth: document.body.scrollWidth,
          activePanel: document.querySelector("#player-data-content")?.dataset.panelLayout || null
        },
        wideScrollContainers: [...document.querySelectorAll("html, body, body *")].map(element => ({
          tag: element.tagName.toLowerCase(), id: element.id || "",
          className: typeof element.className === "string" ? element.className : "",
          clientWidth: element.clientWidth, scrollWidth: element.scrollWidth,
          overflowX: getComputedStyle(element).overflowX
        })).filter(element => element.scrollWidth > element.clientWidth + 1).slice(0, 30),
        pseudoElements: [...document.querySelectorAll("body *")].flatMap(element =>
          ["::before", "::after"].map(pseudo => {
            const style = getComputedStyle(element, pseudo);
            const rect = element.getBoundingClientRect();
            return { owner: element.id || element.className || element.tagName.toLowerCase(),
              pseudo, content: style.content, position: style.position, width: style.width,
              left: style.left, right: style.right, transform: style.transform,
              ownerLeft: Math.round(rect.left * 10) / 10, ownerRight: Math.round(rect.right * 10) / 10 };
          }).filter(item => item.content !== "none" && item.content !== "normal")
        ).slice(0, 50),
        overflowElements: [...document.querySelectorAll("body *")].map(element => {
          const rect = element.getBoundingClientRect();
          const style = getComputedStyle(element);
          return {
            tag: element.tagName.toLowerCase(),
            id: element.id || "",
            className: typeof element.className === "string" ? element.className : "",
            left: Math.round(rect.left * 10) / 10,
            right: Math.round(rect.right * 10) / 10,
            width: Math.round(rect.width * 10) / 10,
            position: style.position,
            whiteSpace: style.whiteSpace
          };
        }).filter(element => element.right > window.innerWidth + 1 || element.left < -1)
          .sort((a, b) => b.right - a.right).slice(0, 20),
        scrollOverflowElements: [...document.querySelectorAll("html, body, body *")].map(element => {
          const style = getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          const before = getComputedStyle(element, "::before");
          const after = getComputedStyle(element, "::after");
          return {
            tag: element.tagName.toLowerCase(),
            id: element.id || "",
            className: typeof element.className === "string" ? element.className : "",
            clientWidth: element.clientWidth,
            scrollWidth: element.scrollWidth,
            left: Math.round(rect.left * 10) / 10,
            right: Math.round(rect.right * 10) / 10,
            gridTemplateColumns: style.gridTemplateColumns,
            minWidth: style.minWidth,
            whiteSpace: style.whiteSpace,
            children: ["FORM", "LABEL"].includes(element.tagName) ? [...element.children].map(child => {
              const childStyle = getComputedStyle(child);
              const childRect = child.getBoundingClientRect();
              return {
                tag: child.tagName.toLowerCase(),
                id: child.id || "",
                width: Math.round(childRect.width * 10) / 10,
                clientWidth: child.clientWidth,
                scrollWidth: child.scrollWidth,
                minWidth: childStyle.minWidth,
                whiteSpace: childStyle.whiteSpace,
                text: (child.tagName === "SELECT" ? [...child.options].map(option => option.textContent).join(" | ") : child.textContent).slice(0, 240)
              };
            }) : [],
            before: before.content !== "none" && before.content !== "normal" ? { content: before.content, width: before.width, position: before.position } : null,
            after: after.content !== "none" && after.content !== "normal" ? { content: after.content, width: after.width, position: after.position } : null
          };
        }).filter(element => element.scrollWidth > element.clientWidth + 1)
          .sort((a, b) => b.scrollWidth - a.scrollWidth).slice(0, 30),
        workspaceColumns,
        workspaceDisplay: workspaceStyle.display,
        workspaceFlexDirection: workspaceStyle.flexDirection,
        mainContentWidth: document.querySelector("#main-content").getBoundingClientRect().width,
        navigationColumns: getComputedStyle(navigation).gridTemplateColumns.trim().split(/\s+/).length,
        groupColumns: getComputedStyle(navigation.querySelector(".panel-group")).gridTemplateColumns.trim().split(/\s+/).length
      };
    });
    assert.equal(layout.workspaceColumns, 1, `Mobile layout should use one workspace column at ${width}px`);
    assert.equal(layout.navigationColumns, 1, `Mobile navigation groups should stack at ${width}px`);
    assert.equal(layout.groupColumns, 2, `Each mobile navigation group should use two item columns at ${width}px`);
    assert.ok(layout.mainContentWidth >= layout.viewportWidth - 2,
      `Mobile game content did not use the viewport width at ${width}px`);
    assert.ok(layout.documentWidth <= layout.viewportWidth + 1, `Mobile layout has horizontal overflow at ${width}px: ${JSON.stringify(layout)}`);
    mobileLayouts.push(layout);
  }
  // Validate all 29 panels at a phone viewport: the document stays fixed
  // while the selected panel itself is the only vertical scroll container.
  await page.setViewportSize({ width: 390, height: 844 });
  for (let panelIndex = 0; panelIndex < 29; panelIndex += 1) {
    if (await page.locator("#menu-toggle").getAttribute("aria-expanded") !== "true") {
      await page.locator("#menu-toggle").click();
    }
    await page.locator(`#panel-navigation .panel-link[data-panel-index="${panelIndex}"]`).click();
    const metrics = await page.evaluate(() => {
      const root = document.documentElement;
      const body = document.body;
      const main = document.querySelector("#main-content");
      const panel = document.querySelector("#player-data-panel");
      return {
        viewportHeight: window.innerHeight,
        documentHeight: Math.max(root.scrollHeight, body.scrollHeight),
        mainHeight: main?.clientHeight || 0,
        panelHeight: panel?.clientHeight || 0,
        panelScrollHeight: panel?.scrollHeight || 0,
        mainOverflowY: getComputedStyle(main).overflowY,
        panelOverflowY: getComputedStyle(panel).overflowY
      };
    });
    assert.ok(metrics.documentHeight <= metrics.viewportHeight + 2,
      `Mobile panel ${panelIndex + 1} expanded the document: ${JSON.stringify(metrics)}`);
    assert.equal(metrics.mainOverflowY, "hidden",
      `Mobile main shell must remain fixed on panel ${panelIndex + 1}`);
    if (panelIndex === 0) {
      assert.equal(metrics.panelOverflowY, "hidden",
        "The home gameplay surface must stay fixed; its scene and GM controls are already contained in the viewport");
    } else {
      assert.ok(["auto", "scroll"].includes(metrics.panelOverflowY),
        `Mobile detail panel ${panelIndex + 1} must scroll internally: ${JSON.stringify(metrics)}`);
    }
  }
  const mobileLayout = mobileLayouts[1];
  assert.deepEqual(localApiRequests, [], "Local UI attempted to call a server API or account endpoint");
  assert.deepEqual(pageErrors, [], "Real local UI raised an uncaught browser error: " + JSON.stringify({ pageErrors, uiConsoleErrors, uiFailedRequests }));

  // Export the archived incompatible original through the real save panel before
  // exporting the active campaign for a separate-device restoration check.
  // Mobile panel selection closes the drawer; reopen it before selecting the save panel.
  if (await page.locator("#menu-toggle").isVisible()
      && await page.locator("#menu-toggle").getAttribute("aria-expanded") !== "true") {
    await page.locator("#menu-toggle").click();
  }
  await page.locator("#panel-navigation").getByRole("button", { name: "저장 UI", exact: true }).click();
  const archivedSaveSelect = page.locator('#player-data-content select[aria-label="보관된 세이브 원본 선택"]');
  await archivedSaveSelect.waitFor({ state: "visible", timeout: 30_000 });
  assert.ok(await archivedSaveSelect.locator("option").count() > 0,
    "Save panel did not list the incompatible original preserved during import validation");
  const [archivedDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "보관본 원본 내보내기" }).click()
  ]);
  assert.match(archivedDownload.suggestedFilename(), /^wuxia-rpg-archived-save-/,
    "Save panel did not export the archived original with a distinct backup filename");
  const archivedSaveText = await readFile(await archivedDownload.path(), "utf8");
  assert.ok(archivedSaveText.includes('"rules_hash"'),
    "Archived original export did not contain the original save envelope");
  // Export through the actual save panel, then import into a fresh browser context
  // with an empty IndexedDB to verify first-launch cross-device restoration.
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "세이브 파일 내보내기" }).click()
  ]);
  const exportedSaveText = await readFile(await download.path(), "utf8");
  const transferContext = await browser.newContext({ acceptDownloads: true });
  // Keep the isolated save-transfer profile offline and deterministic too.
  await transferContext.route("https://api.openverse.org/v1/images/**", async route => {
    const requestUrl = new URL(route.request().url());
    const query = requestUrl.searchParams.get("q") || "";
    const kind = /adult woman|\\bfemale\\b|\\bwoman\\b|portrait/i.test(query)
      ? (/elderly martial arts master/i.test(query) ? "elder"
        : /adult woman|\\bfemale\\b|\\bwoman\\b/i.test(query) ? "female" : "male")
      : "scene";
    const title = kind === "female"
      ? "Chinese wuxia webtoon elegant adult woman portrait manhua illustration"
      : kind === "elder"
        ? "Chinese wuxia manhua elderly martial arts master portrait hand drawn illustration"
        : kind === "male"
          ? "Chinese wuxia webtoon calm mature adult male portrait manhua illustration"
          : query + " Chinese wuxia manhua webtoon hand drawn illustrated 2D game background art";
    await route.fulfill({ json: { results: [{
      title, thumbnail: `https://assets.example.test/${kind}-portrait.png`,
      foreign_landing_url: `https://images.example.test/source/${kind}`,
      detail_url: `https://images.example.test/detail/${kind}`,
      license: "by", license_version: "4.0",
      license_url: "https://creativecommons.org/licenses/by/4.0/",
      creator: "Browser smoke fixture", width: 1600, height: 1000, mature: false, tags: []
    }] } });
  });
  await transferContext.route("https://assets.example.test/**", route => route.fulfill({
    status: 200, contentType: "image/png",
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lWQAAAAASUVORK5CYII=", "base64")
  }));
  const transferPage = await transferContext.newPage();
  transferPage.on("pageerror", error => pageErrors.push(error.message));
  transferPage.on("request", request => {
    if (/\/api\/v1\/|\/auth\/kakao\//.test(request.url())) localApiRequests.push(request.url());
  });
  await transferPage.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
  await transferPage.waitForFunction(() => Boolean(window.localEngineReady && window.localGameEngine));
  await transferPage.locator("#title-enter-world").waitFor({ state: "visible" });
  await transferPage.locator("#title-enter-world").click();
  await transferPage.waitForFunction(() => {
    const card = document.querySelector("#campaign-create-card");
    return card && !card.hidden && document.querySelector("#wuxia-title-screen")?.hidden;
  }, null, { timeout: 60_000 });
  await transferPage.locator("#campaign-save-import-file").setInputFiles({
    name: "wuxia-rpg-older-save.json",
    mimeType: "application/json",
    buffer: Buffer.from(archivedSaveText)
  });
  await transferPage.waitForFunction(() =>
    (document.querySelector("#campaign-save-import-result")?.textContent || "").includes("보관했습니다"),
  null, { timeout: 30_000 });
  assert.equal(await transferPage.locator("#campaign-save-archive-controls").isVisible(), true,
    "First-launch screen did not expose the preserved incompatible save");
  const campaignArchiveDownloadPromise = transferPage.waitForEvent("download", { timeout: 5_000 }).catch(() => null);
  await transferPage.getByRole("button", { name: "보관본 원본 내보내기" }).click();
  const campaignArchiveDownload = await campaignArchiveDownloadPromise;
  if (!campaignArchiveDownload) {
    const diagnostics = await transferPage.evaluate(() => ({
      archiveResult: document.querySelector("#campaign-save-archive-result")?.textContent || "",
      selectedKey: document.querySelector("#campaign-save-archive-select")?.value || "",
      optionCount: document.querySelector("#campaign-save-archive-select")?.options.length || 0,
      buttonDisabled: document.querySelector("#campaign-save-archive-export-button")?.disabled,
      buttonText: document.querySelector("#campaign-save-archive-export-button")?.textContent || "",
    }));
    throw new Error("Campaign archived-save download did not start: " + JSON.stringify(diagnostics));
  }
  assert.match(campaignArchiveDownload.suggestedFilename(), /^wuxia-rpg-archived-save-/);
  assert.equal(await readFile(await campaignArchiveDownload.path(), "utf8"), archivedSaveText,
    "First-launch screen did not export the incompatible original byte-for-byte");
  await transferPage.locator("#campaign-save-import-file").setInputFiles({
    name: "wuxia-rpg-save.json",
    mimeType: "application/json",
    buffer: Buffer.from(exportedSaveText)
  });
  await transferPage.waitForFunction(() => {
    const panel = document.querySelector("#player-data-panel");
    return panel && !panel.hidden;
  }, null, { timeout: 60_000 });
  const transferredState = await transferPage.evaluate(() => window.localGameEngine.snapshot());
  assert.equal(transferredState.state.player?.name, uiRestored.playerName, "Save file did not restore the player on a fresh browser context");
  assert.equal(transferredState.state.world_tick_shijin, explicitlyAdvanced.state.world_tick_shijin, "Save file did not restore the world clock on a fresh browser context");
  assert.deepEqual(localApiRequests, [], "Cross-context save transfer attempted a server API or account endpoint");
  assert.deepEqual(pageErrors, [], "Cross-context save transfer raised an uncaught browser error");
  await transferContext.close();
  console.log("Browser Worker + IndexedDB + real UI + offline pause + mobile + file transfer smoke passed:", JSON.stringify({ browserEngine,
    ...result, panelCount: uiRestored.panelCount, closedTabTick: afterClosedTab.state.world_tick_shijin,
    mobileLayout, transferredWorldTick: transferredState.state.world_tick_shijin
  }));
} finally {
  await browser?.close();
  server?.kill("SIGTERM");
  await rm(fixturePath, { force: true });
  await rm(projectSubpath, { force: true });
}
