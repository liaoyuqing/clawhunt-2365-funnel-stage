"""Dump the generated OpenAPI document to docs/openapi.json."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app

OUT = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    schema = app.openapi()
    OUT.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", OUT.relative_to(OUT.parents[1]))
    print("paths:", ", ".join(sorted(schema["paths"])))
    print("schemas:", ", ".join(sorted(schema["components"]["schemas"])))


if __name__ == "__main__":
    main()