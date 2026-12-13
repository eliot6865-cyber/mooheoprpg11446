import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { pathToFileURL } from "node:url";

const pyodidePackageDirectory = process.env.PYODIDE_PACKAGE_DIR ?? path.join(repositoryRoot, "node_modules", "pyodide");
const { loadPyodide } = await import(pathToFileURL(path.join(pyodidePackageDirectory, "pyodide.mjs")).href);

const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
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

const output = await pyodide.runPythonAsync(`
import json
import sys
from app.domain.models import GameState
from app.services.session import GameSession

initial = GameState()
session = GameSession(initial)
before = session.snapshot()
after = session.advance_time(1, expected_world_tick=before.world_tick_shijin)

json.dumps({
    "python": sys.version.split()[0],
    "platform": sys.platform,
    "before_tick": before.world_tick_shijin,
    "after_tick": after.world_tick_shijin,
    "state_type": type(after).__name__,
})
`);

const result = JSON.parse(output);
assert.equal(result.platform, "emscripten");
assert.equal(result.after_tick, result.before_tick + 1);
assert.equal(result.state_type, "GameState");

console.log("Pyodide engine smoke passed:", result);
