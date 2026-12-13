import { LocalGameEngine } from "./local-engine.mjs";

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
