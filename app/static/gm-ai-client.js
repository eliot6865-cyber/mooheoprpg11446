(() => {
  "use strict";

  const endpoint = String(window.WUXIA_GM_AI_ENDPOINT || "").trim().replace(/\/+$/, "");

  function isConfigured() {
    if (!endpoint) return false;
    try {
      const url = new URL(endpoint);
      return url.protocol === "https:" && !url.username && !url.password
        && !url.search && !url.hash;
    } catch {
      return false;
    }
  }

  async function turn(payload) {
    if (!isConfigured()) {
      throw new Error("AI GM 연결 주소가 아직 설정되지 않았습니다.");
    }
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
    } catch {
      throw new Error("AI GM 서버가 올바른 응답을 반환하지 않았습니다.");
    }
    if (!response.ok) {
      const error = new Error(typeof result.error === "string" ? result.error : "AI GM 요청에 실패했습니다.");
      if (typeof result.code === "string") error.code = result.code;
      throw error;
    }
    if (!result || typeof result.kind !== "string" || typeof result.narration !== "string") {
      throw new Error("AI GM 응답 형식이 올바르지 않습니다.");
    }
    return result;
  }

  window.WuxiaGmAI = Object.freeze({ isConfigured, turn });
})();
