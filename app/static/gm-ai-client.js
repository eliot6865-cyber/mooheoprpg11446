(() => {
  "use strict";
  const endpoint = String(window.WUXIA_GM_AI_ENDPOINT || "").trim().replace(/\/+$/, "");
  const localAI = window.WuxiaGmLocalAI;
  let dailyQuotaExhausted = false;
  let remoteFallbackUntil = 0;
  function remoteConfigured() {
    if (!endpoint) return false;
    try {
      const url = new URL(endpoint);
      const loopbackHost = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
      const secureTransport = url.protocol === "https:" || (url.protocol === "http:" && loopbackHost);
      return secureTransport && !url.username && !url.password && !url.search && !url.hash;
    } catch (error) {
      return false;
    }
  }
  function isConfigured() {
    return remoteConfigured() || Boolean(localAI && localAI.isSupported());
  }
  function onLocalProgress(listener) {
    if (localAI && typeof localAI.setProgressListener === "function") localAI.setProgressListener(listener);
  }
  async function remoteTurn(payload) {
    const response = await fetch(endpoint + "/api/gm/turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
      body: JSON.stringify(payload)
    });
    let result;
    try {
      result = await response.json();
    } catch (error) {
      const invalidResponse = new Error("AI GM 서버가 올바른 응답을 반환하지 않았습니다.");
      invalidResponse.status = response.status >= 500 ? response.status : 502;
      throw invalidResponse;
    }
    if (!response.ok) {
      const error = new Error(typeof result.error === "string" ? result.error : "AI GM 요청에 실패했습니다.");
      if (typeof result.code === "string") error.code = result.code;
      error.status = response.status;
      throw error;
    }
    if (!result || typeof result.kind !== "string" || typeof result.narration !== "string"
        || typeof result.continuity_summary !== "string") {
      const error = new Error("AI GM 응답 형식이 올바르지 않습니다.");
      error.status = 502;
      throw error;
    }
    result.provider = "cloudflare";
    return result;
  }
  function canUseLocalFallback(error) {
    return error && (
      error.code === "AI_DAILY_QUOTA_EXCEEDED"
      || error.code === "AI_CAPACITY_BUSY"
      || (Number.isInteger(error.status) && error.status >= 500)
      || error instanceof TypeError
    );
  }
  async function turn(payload) {
    if (remoteConfigured() && !dailyQuotaExhausted && Date.now() >= remoteFallbackUntil) {
      try {
        const result = await remoteTurn(payload);
        remoteFallbackUntil = 0;
        return result;
      } catch (error) {
        if (error && error.code === "AI_DAILY_QUOTA_EXCEEDED") dailyQuotaExhausted = true;
        else if (error && error.code === "AI_CAPACITY_BUSY") remoteFallbackUntil = Date.now() + 60_000;
        else if ((Number.isInteger(error && error.status) && error.status >= 500) || error instanceof TypeError) remoteFallbackUntil = Date.now() + 30_000;
        if (!canUseLocalFallback(error)) throw error;
      }
    }
    if (!localAI || !localAI.isSupported()) {
      const unavailable = new Error(remoteConfigured()
        ? "클라우드 AI를 사용할 수 없고, 이 브라우저는 기기 내 AI(WebGPU)를 지원하지 않습니다. 게임 엔진과 저장 데이터는 그대로 유지됩니다."
        : "AI GM 서버 주소가 설정되지 않았고, 이 브라우저에서도 기기 내 AI(WebGPU)를 사용할 수 없습니다.");
      unavailable.code = "LOCAL_AI_UNAVAILABLE";
      throw unavailable;
    }
    return localAI.turn(payload);
  }
  async function prepare() {
    if (remoteConfigured()) return { provider: "cloudflare", ready: true };
    if (!localAI || !localAI.isSupported() || typeof localAI.prepare !== "function") {
      const unavailable = new Error("이 브라우저에서는 WebGPU를 사용할 수 없어 기기 내 AI 모델을 다운로드할 수 없습니다. 지원되는 브라우저에서 다시 시도하거나 Cloudflare 무료 AI 연결을 설정해야 합니다.");
      unavailable.code = "LOCAL_AI_UNAVAILABLE";
      throw unavailable;
    }
    return localAI.prepare();
  }
  window.WuxiaGmAI = Object.freeze({
    isConfigured: isConfigured,
    prepare: prepare,
    remoteConfigured: remoteConfigured,
    onLocalProgress: onLocalProgress,
    turn: turn
  });
})();