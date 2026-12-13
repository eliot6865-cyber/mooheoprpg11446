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
  const completions = options.completions || {
    choices: [{
      finish_reason: "stop",
      message: {
        content: JSON.stringify({
          kind: "conversation",
          narration: "주모가 잔을 내려놓고 조용히 말을 건넨다.",
          continuity_summary: "객잔에서 주모와 대화를 나눴다."
        })
      }
    }]
  };
  const webllm = {
    async CreateMLCEngine(modelId, config) {
      engineCalls += 1;
      assert.equal(modelId, "Qwen3.5-0.8B-q4f16_1-MLC");
      assert.equal(typeof config.initProgressCallback, "function");
      return {
        chat: {
          completions: {
            async create(request) {
              generationCalls += 1;
              assert.equal(request.response_format.type, "json_object");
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
        return options.adapter === null ? null : {};
      }
    }
  };
  const window = {};
  vm.runInNewContext(source, { window, navigator, __mockWebLLM: webllm });
  return {
    api: window.WuxiaGmLocalAI,
    counts: () => ({ adapterCalls, engineCalls, generationCalls })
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
  assert.equal(second.provider, "device");
  assert.deepEqual(local.counts(), { adapterCalls: 1, engineCalls: 1, generationCalls: 2 });
});
