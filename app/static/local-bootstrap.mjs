import { LocalGameEngine } from "./local-engine.mjs?v=20261213am";

const engine = new LocalGameEngine();
window.localGameEngine = engine;
window.localEngineReady = engine.initialize().then(initialized => {
  window.__startingBackgroundData = initialized.starting_backgrounds || [];
  return initialized;
}).catch(error => {
  window.localEngineError = error;
  throw error;
});
window.localEngineReady.then(
  () => document.dispatchEvent(new Event("local-engine-ready")),
  () => document.dispatchEvent(new Event("local-engine-ready"))
);

window.startNewLocalCampaign = async () => {
  const previous = window.localGameEngine;
  if (!previous) throw new Error("로컬 게임 엔진이 준비되지 않았습니다.");
  const previousSave = await previous.exportSave();
  await previous.saveStore.archive(previousSave);
  previous.terminate();
  const fresh = new LocalGameEngine();
  window.localGameEngine = fresh;
  window.localEngineReady = fresh.initialize({ resumeExisting: false }).then(initialized => {
    window.__startingBackgroundData = initialized.starting_backgrounds || [];
    return initialized;
  });
  return window.localEngineReady;
};
