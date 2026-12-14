import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const source = await readFile(new URL("../app/static/gm-ai-client.js", import.meta.url), "utf8");
const payload = { mode: "turn", player_input: "객잔에 들어간다." };

function createClient(options = {}) {
  let remoteCalls = 0;
  let localCalls = 0;
  const local = {
    isSupported: () => options.localSupported !== false,
    setProgressListener: () => {},
    async turn(input) {
      localCalls += 1;
      return { kind: "conversation", narration: "기기 내 서술", continuity_summary: "객잔에 들어왔다.", provider: "device", input };
    }
  };
  const window = {
    WUXIA_GM_AI_ENDPOINT: options.endpoint === undefined ? "https://gm.example.workers.dev" : options.endpoint,
    WuxiaGmLocalAI: local
  };
  const fetch = async () => {
    remoteCalls += 1;
    if (options.fetchError) throw options.fetchError;
    return options.response || {
      ok: true,
      status: 200,
      async json() {
        return { kind: "conversation", narration: "클라우드 서술", continuity_summary: "객잔에서 대화했다." };
      }
    };
  };
  vm.runInNewContext(source, { window, fetch, URL, TypeError });
  return { api: window.WuxiaGmAI, counts: () => ({ remoteCalls, localCalls }) };
}

test("daily cloud quota automatically switches to local inference", async () => {
  const client = createClient({
    response: {
      ok: false,
      status: 429,
      async json() { return { code: "AI_DAILY_QUOTA_EXCEEDED", error: "quota" }; }
    }
  });
  const result = await client.api.turn(payload);
  const nextResult = await client.api.turn(payload);
  assert.equal(result.provider, "device");
  assert.equal(nextResult.provider, "device");
  assert.equal(client.counts().remoteCalls, 1);
  assert.equal(client.counts().localCalls, 2);
});

test("healthy cloud responses stay on the cloud provider", async () => {
  const client = createClient();
  const result = await client.api.turn(payload);
  assert.equal(result.provider, "cloudflare");
  assert.equal(client.counts().remoteCalls, 1);
  assert.equal(client.counts().localCalls, 0);
});

test("invalid player requests do not silently fall back", async () => {
  const client = createClient({
    response: {
      ok: false,
      status: 400,
      async json() { return { code: "INVALID_REQUEST", error: "bad request" }; }
    }
  });
  await assert.rejects(client.api.turn(payload), /bad request/);
  assert.equal(client.counts().localCalls, 0);
});

test("HTTP cloud endpoints are allowed only on loopback for local browser smoke tests", async () => {
  const localHttp = createClient({ endpoint: "http://127.0.0.1:4173" });
  const localResult = await localHttp.api.turn(payload);
  assert.equal(localResult.provider, "cloudflare");
  assert.equal(localHttp.counts().remoteCalls, 1);

  const remoteHttp = createClient({ endpoint: "http://gm.example.workers.dev" });
  const remoteResult = await remoteHttp.api.turn(payload);
  assert.equal(remoteResult.provider, "device");
  assert.equal(remoteHttp.counts().remoteCalls, 0);
});

test("local inference is used directly when no cloud endpoint is configured", async () => {
  const client = createClient({ endpoint: "" });
  const result = await client.api.turn(payload);
  assert.equal(result.provider, "device");
  assert.equal(client.counts().remoteCalls, 0);
  assert.equal(client.counts().localCalls, 1);
});

test("local fallback reports unsupported WebGPU devices clearly", async () => {
  const client = createClient({
    localSupported: false,
    response: {
      ok: false,
      status: 429,
      async json() { return { code: "AI_DAILY_QUOTA_EXCEEDED", error: "quota" }; }
    }
  });
  await assert.rejects(client.api.turn(payload), /WebGPU/);
  assert.equal(client.counts().localCalls, 0);
});

test("temporary cloud capacity failures cool down remote retries while local narration continues", async () => {
  const client = createClient({
    response: {
      ok: false,
      status: 503,
      async json() { return { code: "AI_CAPACITY_BUSY", error: "busy" }; }
    }
  });
  const first = await client.api.turn(payload);
  const second = await client.api.turn(payload);
  assert.equal(first.provider, "device");
  assert.equal(second.provider, "device");
  assert.equal(client.counts().remoteCalls, 1);
  assert.equal(client.counts().localCalls, 2);
});
