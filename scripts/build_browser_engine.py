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

    canonical_files = sorted(CANONICAL_DOCS.glob("*.md"), key=lambda item: item.name)
    if len(canonical_files) != 7 or not APPROVED_ADDENDUM.is_file():
        raise RuntimeError("canonical rule source set is incomplete")
    digest = sha256()
    for source in [*canonical_files, APPROVED_ADDENDUM]:
        relative = source.relative_to(ROOT).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\\0")
        digest.update(source.read_bytes())
        digest.update(b"\\0")

    manifest_path = OUTPUT.parent / "python-files.json"
    manifest_path.write_text(
        json.dumps({
            "schema_version": 1,
            "rule_version": "1.1",
            "world_version": "2.0",
            "rules_hash": f"sha256:{digest.hexdigest()}",
            "files": manifest,
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Packaged {len(manifest)} Python source files into {OUTPUT.parent}")


if __name__ == "__main__":
    main()
