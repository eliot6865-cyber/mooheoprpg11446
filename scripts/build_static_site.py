#!/usr/bin/env python3
"""Build a repo-subpath-safe static browser distribution for zero-cost hosting."""

from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "app" / "static"
OUTPUT = ROOT / "dist"
STATIC_OUTPUT = OUTPUT / "static"


def replace_required(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise RuntimeError(f"Expected {label} source pattern was not found")
    return text.replace(old, new)


def main() -> None:
    manifest = SOURCE / "engine" / "python-files.json"
    if not manifest.is_file():
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_browser_engine.py")],
            cwd=ROOT,
            check=True,
        )
    if not manifest.is_file():
        raise RuntimeError("Browser Python engine manifest was not generated")

    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)
    shutil.copytree(SOURCE, STATIC_OUTPUT)

    # Generated character art is kept as text-safe base64 in source control and
    # decoded into the deployable binary asset during the static build.
    encoded_art = STATIC_OUTPUT / "art" / "characters" / "so-yeonhwa.webp.b64"
    if encoded_art.is_file():
        art_bytes = base64.b64decode(encoded_art.read_text(encoding="ascii").strip(), validate=True)
        if not art_bytes.startswith(b"RIFF") or art_bytes[8:12] != b"WEBP":
            raise RuntimeError("Generated character art is not a valid WebP asset")
        decoded_art = encoded_art.with_suffix("")
        decoded_art.write_bytes(art_bytes)
        encoded_art.unlink()

    index = (SOURCE / "index.html").read_text(encoding="utf-8")
    for asset in ("styles.css", "local-bootstrap.mjs", "app.js", "character-setup.js"):
        cache_version = "?v=20261213z" if asset in {"styles.css", "app.js", "character-setup.js"} else ""
        index = replace_required(
            index,
            f'="/static/{asset}"',
            f'="./static/{asset}{cache_version}"',
            f"index asset {asset}",
        )
    if 'href="/static/' in index or 'src="/static/' in index:
        raise RuntimeError("Static index still contains an origin-root asset path")
    (OUTPUT / "index.html").write_text(index, encoding="utf-8")

    engine_path = STATIC_OUTPUT / "local-engine.mjs"
    engine = engine_path.read_text(encoding="utf-8")
    engine = replace_required(
        engine,
        'workerUrl = "/static/engine-worker.js"',
        'workerUrl = new URL("./engine-worker.js", import.meta.url)',
        "local Worker URL",
    )
    if "/static/" in engine:
        raise RuntimeError("Static engine still contains an origin-root asset path")
    engine_path.write_text(engine, encoding="utf-8")

    worker_path = STATIC_OUTPUT / "engine-worker.js"
    worker = worker_path.read_text(encoding="utf-8")
    worker = replace_required(
        worker,
        'fetch("/static/engine/python-files.json", { cache: "no-cache" })',
        'fetch(new URL("./engine/python-files.json", import.meta.url), { cache: "no-cache" })',
        "Python engine manifest URL",
    )
    worker = replace_required(
        worker,
        '`/static/engine/python/${relativePath}`',
        'new URL(`./engine/python/${relativePath}`, import.meta.url)',
        "Python engine source URL",
    )
    if "/static/" in worker:
        raise RuntimeError("Static Worker still contains an origin-root asset path")
    worker_path.write_text(worker, encoding="utf-8")

    (OUTPUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Built repo-subpath-safe static browser site: {OUTPUT}")


if __name__ == "__main__":
    main()
