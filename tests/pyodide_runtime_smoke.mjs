import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const pyodidePackageDirectory = process.env.PYODIDE_PACKAGE_DIR ?? path.join(repositoryRoot, "node_modules", "pyodide");
const { loadPyodide } = await import(pathToFileURL(path.join(pyodidePackageDirectory, "pyodide.mjs")).href);
const pyodide = await loadPyodide();

await pyodide.loadPackage("pydantic");

async function collectPythonFiles(directory) {
  const entries = await readdir(directory, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const fullPath = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      files.push(...await collectPythonFiles(fullPath));
    } else if (entry.isFile() && entry.name.endsWith(".py")) {
      files.push(fullPath);
    }
  }
  return files;
}

const pythonFiles = await collectPythonFiles(path.join(repositoryRoot, "app"));
for (const filePath of pythonFiles) {
  const relativePath = path.relative(repositoryRoot, filePath).split(path.sep).join("/");
  const targetPath = path.posix.join("/home/pyodide", relativePath);
  pyodide.FS.mkdirTree(path.posix.dirname(targetPath));
  pyodide.FS.writeFile(targetPath, await readFile(filePath, "utf8"));
}

pyodide.runPython('import sys; sys.path.insert(0, "/home/pyodide")');

let output;
try {
  output = await pyodide.runPythonAsync(`
import json
import sys
from app.domain.models import GameState
from app.services.session import GameSession
from app.services.player_character_creation_actions import PlayerCharacterCreationActions
from app.services.local_save import create_local_save_record, restore_local_save_record

print("Pyodide smoke: import completed")
initial = GameState()
session = GameSession(initial)
print("Pyodide smoke: empty session created")
before = session.snapshot()

# Exercise the existing canonical first-campaign workflow in WebAssembly.
creation = PlayerCharacterCreationActions(session)
print("Pyodide smoke: character action service imported")
draft_state = creation.create_draft(
    background_id="wandering_martial_artist",
    name="WASM 검증인",
    age=20,
    gender="남성",
    expected_world_tick=before.world_tick_shijin,
)
print("Pyodide smoke: draft created")
draft = draft_state.character_creation_draft
assert draft is not None
confirmed = creation.confirm(expected_world_tick=draft_state.world_tick_shijin)
print("Pyodide smoke: canonical campaign seeded")
assert confirmed.player is not None
assert confirmed.world_state.get("initial_world_seed")
player_view = session.read_player_view()
assert player_view["character_sheet"]["identity"]["name"] == "WASM 검증인"

after = session.advance_time(1, expected_world_tick=confirmed.world_tick_shijin)
assert after.world_tick_shijin == confirmed.world_tick_shijin + 1
rules_hash = "sha256:" + "a" * 64
local_record = create_local_save_record(
    after,
    rule_version="1.1",
    world_version="2.0",
    rules_hash=rules_hash,
)
restored = restore_local_save_record(
    local_record,
    expected_rule_version="1.1",
    expected_world_version="2.0",
    expected_rules_hash=rules_hash,
)
assert restored == after

json.dumps({
    "python": sys.version.split()[0],
    "platform": sys.platform,
    "before_tick": before.world_tick_shijin,
    "after_tick": after.world_tick_shijin,
    "state_type": type(after).__name__,
    "player_created": after.player is not None,
    "npc_count": len(after.npcs),
    "player_view": player_view["character_sheet"]["identity"]["name"],
})
`);
} catch (error) {
  console.error("Pyodide engine smoke failed:", error?.message || String(error));
  console.error(error?.stack || "No JavaScript stack was provided");
  throw error;
}

const result = JSON.parse(output);
assert.equal(result.platform, "emscripten");
assert.equal(result.after_tick, result.before_tick + 1);
assert.equal(result.state_type, "GameState");

console.log("Pyodide engine smoke passed:", result);
