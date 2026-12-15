(() => {
  "use strict";
  const screen = document.getElementById("wuxia-title-screen");
  if (!screen) return;
  const enter = document.getElementById("title-enter-world");
  const resume = document.getElementById("title-resume-save");
  const importSave = document.getElementById("title-load-save");
  const pending = document.querySelector(".data-pending");
  const existing = document.getElementById("existing-save-choice");
  const campaign = document.getElementById("campaign-create-card");
  const background = document.getElementById("starting-background-card");
  const resumeButton = document.getElementById("resume-existing-game");
  const importButton = document.getElementById("campaign-save-import-button");
  const autoResumeKey = "wuxia:auto-resume-after-character-confirm";
  const wasCharacterJustConfirmed = () => {
    try { return window.sessionStorage.getItem(autoResumeKey) === "1"; }
    catch { return false; }
  };
  enter.disabled = true;
  function leaveTitle() {
    screen.hidden = true;
    if (pending) pending.hidden = false;
    document.body.classList.remove("game-active");
  }
  enter?.addEventListener("click", () => {
    leaveTitle();
    if (existing && !existing.hidden) {
      existing.scrollIntoView({behavior:"smooth",block:"start"});
    } else {
      if (background) background.hidden = false;
      if (campaign) campaign.hidden = false;
      background?.scrollIntoView({behavior:"smooth",block:"start"});
    }
  });
  resume?.addEventListener("click", () => resumeButton?.click());
  importSave?.addEventListener("click", () => {
    leaveTitle();
    if (campaign) campaign.hidden = false;
    if (background && existing && !existing.hidden) background.hidden = true;
    window.setTimeout(() => importButton?.click(), 80);
    campaign?.scrollIntoView({behavior:"smooth",block:"start"});
  });
  const showResumeIfAvailable = () => {
    if (existing && !existing.hidden) resume.hidden = false;
  };
  showResumeIfAvailable();
  if (existing) new MutationObserver(showResumeIfAvailable).observe(existing,{attributes:true,attributeFilter:["hidden"]});
  const engineReady = window.localEngineReady || new Promise(resolve => {
    document.addEventListener("local-engine-ready", () => resolve(window.localEngineReady), { once:true });
  });
  engineReady.then(initialized => {
    enter.disabled = false;
    if (initialized?.snapshot?.player) {
      resume.hidden = false;
      if (existing) existing.hidden = false;
      if (background) background.hidden = true;
      if (campaign) campaign.hidden = true;
      // Keep a newly confirmed game in the play view after a same-tab reload.
      if (wasCharacterJustConfirmed()) {
        leaveTitle();
        resumeButton?.click();
      }
    } else {
      try { window.sessionStorage.removeItem(autoResumeKey); } catch {}
    }
  }).catch(() => { enter.disabled = false; });
})();
