import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const original = await readFile(new URL("../app/static/gm-ai-local.js", import.meta.url), "utf8");
const source = original.replace("await import(PACKAGE_URL)", "await Promise.resolve(globalThis.__mockWebLLM)");
assert.notEqual(source, original, "test harness must replace the pinned WebLLM import");

function createLocal(options = {}) {
  let adapterCalls = 0;
  let engineCalls = 0;
  let generationCalls = 0;
  let lastUserContent = null;
  let lastSystemContent = null;
  const completions = options.completions || {
    choices: [{
      finish_reason: "stop",
      message: {
        content: JSON.stringify({
          kind: "conversation",
          narration: "주모가 잔을 내려놓고 조용히 말을 건넨다.",
          continuity_summary: "객잔에서 주모와 대화를 나눴다.",
          suggestions: ["주모에게 객잔의 사정을 묻는다.", "주변 손님들의 대화를 듣는다."]
        })
      }
    }]
  };
  const webllm = {
    async CreateMLCEngine(modelId, config) {
      engineCalls += 1;
      const expectedModel = (options.adapterFeatures ?? ["shader-f16"]).includes("shader-f16")
        ? "Qwen3.5-0.8B-q4f16_1-MLC"
        : "Qwen3.5-0.8B-q4f32_1-MLC";
      assert.equal(modelId, expectedModel);
      assert.equal(typeof config.initProgressCallback, "function");
      return {
        chat: {
          completions: {
            async create(request) {
              generationCalls += 1;
              lastUserContent = request.messages.find(item => item.role === "user")?.content || null;
              lastSystemContent = request.messages.find(item => item.role === "system")?.content || null;
              assert.equal(request.response_format, undefined, "Local WebLLM must not initialize the failing JSON grammar matcher.");
              assert.ok(request.messages.some(item => item.role === "system"));
              return completions;
            }
          }
        }
      };
    }
  };
  const navigator = {
    gpu: {
      async requestAdapter() {
        adapterCalls += 1;
        return options.adapter === null ? null : {
          features: new Set(options.adapterFeatures ?? ["shader-f16"])
        };
      }
    }
  };
  const window = {};
  vm.runInNewContext(source, { window, navigator, __mockWebLLM: webllm });
  return {
    api: window.WuxiaGmLocalAI,
    counts: () => ({ adapterCalls, engineCalls, generationCalls }),
    lastUserContent: () => lastUserContent,
    lastSystemContent: () => lastSystemContent
  };
}

test("local model validates a real WebGPU adapter before downloading", async () => {
  const local = createLocal({ adapter: null });
  await assert.rejects(local.api.turn({ player_input: "객잔에 들어간다." }), /WebGPU 어댑터/);
  assert.deepEqual(local.counts(), { adapterCalls: 1, engineCalls: 0, generationCalls: 0 });
});

test("local model initializes once, reuses the engine, and returns a narration", async () => {
  const local = createLocal();
  const payload = {
    mode: "turn",
    player_input: "객잔에 들어간다.",
    continuity_summary: "",
    conversation_history: [],
    player_visible_state: { dashboard: { world_clock: { tick: 1 } }, nearby_known_npcs: [] },
    engine_metadata: { rule_version: "1", world_version: "1", rules_hash: "hash", expected_world_tick: 1 },
    command_contract: { action_payload_schemas: {} }
  };
  const first = await local.api.turn(payload);
  const second = await local.api.turn(payload);
  assert.equal(first.provider, "device");
  assert.equal(first.kind, "conversation");
  assert.match(first.narration, /주모가/);
  assert.deepEqual(Array.from(first.suggestions), ["주모에게 객잔의 사정을 묻는다.", "주변 손님들의 대화를 듣는다."]);
  assert.equal(second.provider, "device");
  assert.deepEqual(local.counts(), { adapterCalls: 1, engineCalls: 1, generationCalls: 2 });
});


test("local model selects the portable q4f32 build when shader-f16 is unavailable", async () => {
  const local = createLocal({ adapterFeatures: [] });
  const response = await local.api.turn({
    mode: "turn",
    player_input: "객잔에 들어간다.",
    continuity_summary: "",
    conversation_history: [],
    player_visible_state: { dashboard: { world_clock: { tick: 1 } }, nearby_known_npcs: [] },
    engine_metadata: { rule_version: "1", world_version: "1", rules_hash: "hash", expected_world_tick: 1 },
    command_contract: { action_payload_schemas: {} }
  });
  assert.equal(response.provider, "device");
  assert.equal(local.counts().engineCalls, 1);
  assert.equal(local.counts().adapterCalls, 1);
});

test("large public scenes are reduced to the local model context budget", async () => {
  const local = createLocal();
  const many = Array.from({ length: 80 }, (_, index) => ({
    id: "record-" + index,
    description: "강호의 공개 기록과 현재 장면에 관한 긴 설명 ".repeat(20),
    details: { first: "상세 내용 ".repeat(30), second: "추가 정보 ".repeat(30) }
  }));
  const payload = {
    mode: "turn",
    player_input: "주변을 살펴본다.",
    continuity_summary: "이전 장면 ".repeat(100),
    conversation_history: Array.from({ length: 10 }, () => ({ role: "assistant", content: "이전 대화 ".repeat(100) })),
    player_visible_state: {
      dashboard: { world_clock: { tick: 12 }, location: "청하현" },
      character_sheet: { name: "검객", attributes: { strength: 80, agility: 75 } },
      nearby_known_npcs: many,
      relationships: many,
      quest_journal: many,
      quest_board: many,
      known_information: many,
      public_rumors: many,
      opportunity_journal: many,
      faction_codex: many,
      player_schedule: { entries: many },
      player_travel: many,
      combat_preparation: { notes: many }
    },
    engine_metadata: { rule_version: "1", world_version: "1", rules_hash: "hash", expected_world_tick: 12 },
    command_contract: { action_payload_schemas: Object.fromEntries(many.map((item, index) => ["action_" + index, { required: ["id"], optional: ["description"] }])) }
  };
  const response = await local.api.turn(payload);
  assert.equal(response.provider, "device");
  assert.ok(local.lastUserContent());
  assert.ok(local.lastUserContent().length <= 3_800);
  assert.equal(local.counts().generationCalls, 1);
});


test("local GM receives named NPC and inventory catalogs and never asks players for internal IDs", async () => {
  const local = createLocal();
  const payload = {
    mode: "turn",
    player_input: "소청에게 금창약을 건넨다.",
    continuity_summary: "",
    conversation_history: [],
    player_visible_state: {
      dashboard: { world_clock: { tick: 4 } },
      nearby_known_npcs: [{ character_id: "npc-x", name: "소청" }],
      inventory: { held: [{ item_id: "item-y", name: "금창약", quantity: 2 }] }
    },
    engine_metadata: { rule_version: "1", world_version: "1", rules_hash: "hash", expected_world_tick: 4 },
    command_contract: { action_payload_schemas: {} }
  };
  await local.api.turn(payload);
  const context = JSON.parse(local.lastUserContent());
  assert.equal(context.player_visible_state.nearby_known_npcs[0].character_id, "npc-x");
  assert.equal(context.player_visible_state.inventory.held[0].item_id, "item-y");
  assert.match(local.lastSystemContent(), /플레이어는 NPC·아이템·무공·의뢰·목적지의 내부 ID를 입력하지 않는다/);
  assert.match(local.lastSystemContent(), /내부 ID나 개발자용 식별자를 질문하거나 narration에 노출하지 않는다/);
  assert.match(local.lastSystemContent(), /자유 입력을 제한하거나 강요하지 않는다/);
});
