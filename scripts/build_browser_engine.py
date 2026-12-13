#!/usr/bin/env python3
"""Package the existing Python engine sources for the browser Pyodide worker.

The generated files are deployment assets, not a second source of truth.
Run this script before building or publishing the static web application.
"""
from __future__ import annotations

import json
import shutil
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
CANONICAL_DOCS = ROOT / "docs" / "canon"
APPROVED_ADDENDUM = ROOT / "docs" / "APPROVED_RULES_ADDENDUM_2026-12-11.md"
OUTPUT = APP / "static" / "engine" / "python"


def main() -> None:
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)

    files = sorted(
        path for path in APP.rglob("*.py")
        if path.is_file() and "static" not in path.relative_to(APP).parts
    )
    manifest: list[str] = []
    for source in files:
        relative = source.relative_to(ROOT).as_posix()
        target = OUTPUT / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        manifest.append(relative)

    manifest_path = OUTPUT.parent / "python-files.json"
    manifest_path.write_text(
        json.dumps({"schema_version": 1, "files": manifest}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Packaged {len(manifest)} Python source files into {OUTPUT.parent}")


if __name__ == "__main__":
    main()
