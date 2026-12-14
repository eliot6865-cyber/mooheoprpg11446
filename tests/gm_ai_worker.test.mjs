import assert from "node:assert/strict";
import test from "node:test";
import worker from "../cloudflare/gm-ai-worker/src/index.js";

const origin = "https://eliot6865-cyber.github.io";
const schemas = {
  recover: { required: ["activity", "elapsed_shijin"], positive_integers: ["elapsed_shijin"] },
  travel_start: { required: ["destination_location_id"], optional: ["quest_id"] }
};
const validBody = {
  mode: "turn",
  player_input: "객잔에 들어가 구석 자리에 앉아 주변 대화를 듣는다.",
  conversation_history: [],
  continuity_summary: "",
  player_visible_state: {
    dashboard: { world_clock: { tick: 10 }, character: { name: "검증 캐릭터" } },
    character_codex: []
  },
  engine_metadata: {
    rule_version: "1.1",
    world_version: "2.0",
    rules_hash: "sha256:" + "a".repeat(64),
    expected_world_tick: 10
  },
  command_contract: { action_payload_schemas: schemas }
};

function request(path, body, requestOrigin = origin, method = "POST") {
  return new Request("https://wuxia-gm-ai.example.workers.dev" + path, {
    method,
    headers: {
      Origin: requestOrigin,
      ...(body === undefined ? {} : { "Content-Type": "application/json" })
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) })
  });
}

function envWith(responseFactory) {
  let calls = 0;
  return {
    env: {
      ALLOWED_ORIGIN: origin,
      AI: {
        async run(model, options) {
          calls += 1;
          assert.equal(model, "@cf/zai-org/glm-4.7-flash");
          assert.ok(Array.isArray(options.messages));
          assert.ok(Array.isArray(options.tools));
          assert.equal(options.tool_choice, "required");
          assert.equal(options.tools[0].name, "return_gm_turn");
          assert.deepEqual(options.tools[0].parameters.properties.command.properties.action.enum, Object.keys(validBody.command_contract.action_payload_schemas));
          return responseFactory(options);
        }
      }
    },
    calls: () => calls
  };
}

test("health endpoint is free of inference calls", async () => {
  const mock = envWith(() => { throw new Error("should not call model"); });
  const response = await worker.fetch(request("/health", undefined, origin, "GET"), mock.env);
  assert.equal(response.status, 200);
  assert.equal((await response.json()).ok, true);
  assert.equal(mock.calls(), 0);
});

test("rejects unknown origins before inference", async () => {
  const mock = envWith(() => ({}));
  const response = await worker.fetch(request("/api/gm/turn", validBody, "https://evil.example"), mock.env);
  assert.equal(response.status, 403);
  assert.equal(mock.calls(), 0);
});

test("rejects malformed and oversized player inputs before inference", async () => {
  const mock = envWith(() => ({}));
  const invalid = { ...validBody, player_input: "x".repeat(3001) };
  const response = await worker.fetch(request("/api/gm/turn", invalid), mock.env);
  assert.equal(response.status, 400);
  assert.equal(mock.calls(), 0);
});

test("rejects a mismatched world tick before inference", async () => {
  const mock = envWith(() => ({}));
  const body = {
    ...validBody,
    engine_metadata: { ...validBody.engine_metadata, expected_world_tick: 11 }
  };
  const response = await worker.fetch(request("/api/gm/turn", body), mock.env);
  assert.equal(response.status, 400);
  assert.equal(mock.calls(), 0);
});

test("rejects a full GameState instead of a player-visible projection", async () => {
  const mock = envWith(() => ({}));
  const body = {
    ...validBody,
    player_visible_state: { state: { npcs: [{ secret: "must not be sent" }] } }
  };
  const response = await worker.fetch(request("/api/gm/turn", body), mock.env);
  assert.equal(response.status, 400);
  assert.equal(mock.calls(), 0);
});

test("returns a dialogue-only response without a game command", async () => {
  const mock = envWith(() => ({
    tool_calls: [{
      name: "return_gm_turn",
      arguments: {
        kind: "conversation",
        continuity_summary: "객잔에서 주모와 첫 대화를 나눴다.",
        narration: "주모가 고개를 끄덕이며 말한다. \"어서 오시오. 무엇을 찾으시오?\"",
        suggestions: ["주모에게 객잔 사정을 묻는다.", "주변 손님들의 대화를 듣는다."]
      }
    }]
  }));
  const response = await worker.fetch(request("/api/gm/turn", validBody), mock.env);
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.kind, "conversation");
  assert.equal(result.command, undefined);
  assert.deepEqual(result.suggestions, ["주모에게 객잔 사정을 묻는다.", "주변 손님들의 대화를 듣는다."]);
  assert.equal(mock.calls(), 1);
});

test("rejects more than three GM suggestions or suggestions longer than 80 characters", async () => {
  const mock = envWith(() => ({
    tool_calls: [{
      name: "return_gm_turn",
      arguments: {
        kind: "conversation",
        continuity_summary: "",
        narration: "주변을 살핀다.",
        suggestions: ["하나", "둘", "셋", "넷"]
      }
    }]
  }));
  const response = await worker.fetch(request("/api/gm/turn", validBody), mock.env);
  assert.equal(response.status, 502);
});

test("returns only one validated existing engine action", async () => {
  const mock = envWith(() => ({
    tool_calls: [{
      name: "return_gm_turn",
      arguments: {
        kind: "action",
        continuity_summary: "객잔에 들어가 자리를 잡으려 했다.",
        narration: "객잔 안으로 들어가 자리를 잡으려 한다.",
        command: {
          action: "recover",
          payload: { activity: "휴식", elapsed_shijin: 1 },
          gm_narration: "객잔 안쪽에 자리를 잡는다."
        }
      }
    }]
  }));
  const response = await worker.fetch(request("/api/gm/turn", validBody), mock.env);
  assert.equal(response.status, 200);
  const result = await response.json();
  assert.equal(result.kind, "action");
  assert.equal(result.command.action, "recover");
});

test("rejects unknown action names and malformed action payloads", async () => {
  const mock = envWith(() => ({
    tool_calls: [{
      name: "return_gm_turn",
      arguments: {
        kind: "action",
        continuity_summary: "",
        narration: "행동을 제안한다.",
        command: { action: "invented_action", payload: {}, gm_narration: "시도한다." }
      }
    }]
  }));
  const response = await worker.fetch(request("/api/gm/turn", validBody), mock.env);
  assert.equal(response.status, 502);
});

test("resolution mode never permits a second action", async () => {
  const mock = envWith(() => ({
    tool_calls: [{
      name: "return_gm_turn",
      arguments: {
        kind: "action",
        continuity_summary: "",
        narration: "결과를 설명한다.",
        command: { action: "recover", payload: { activity: "휴식", elapsed_shijin: 1 }, gm_narration: "다시 행동한다." }
      }
    }]
  }));
  const body = {
    ...validBody,
    mode: "resolution",
    player_input: "엔진 결과를 서술해줘.",
    engine_result: { success: true }
  };
  const response = await worker.fetch(request("/api/gm/turn", body), mock.env);
  assert.equal(response.status, 502);
});

test("daily Workers AI quota exhaustion returns a dedicated local-fallback code", async () => {
  const mock = envWith(() => { throw new Error("3036: You have used up your daily free allocation of 10,000 neurons."); });
  const response = await worker.fetch(request("/api/gm/turn", validBody), mock.env);
  assert.equal(response.status, 429);
  const result = await response.json();
  assert.equal(result.code, "AI_DAILY_QUOTA_EXCEEDED");
  assert.match(result.error, /기기 내 AI/);
});

test("temporary AI capacity errors do not masquerade as daily quota exhaustion", async () => {
  const mock = envWith(() => { throw new Error("3040: Capacity temporarily exceeded."); });
  const response = await worker.fetch(request("/api/gm/turn", validBody), mock.env);
  assert.equal(response.status, 503);
  const result = await response.json();
  assert.equal(result.code, "AI_CAPACITY_BUSY");
});

test("preflight exposes only the configured game origin", async () => {
  const mock = envWith(() => ({}));
  const response = await worker.fetch(request("/api/gm/turn", undefined, origin, "OPTIONS"), mock.env);
  assert.equal(response.status, 204);
  assert.equal(response.headers.get("access-control-allow-origin"), origin);
});
