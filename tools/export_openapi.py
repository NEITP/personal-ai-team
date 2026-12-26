"""Export the live dashboard OpenAPI 3.1.0 specification to docs/openapi.json."""

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.openapi_spec import build_openapi_spec  # noqa: E402


def main():
    out_path = PROJECT_ROOT / "docs" / "openapi.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    spec = build_openapi_spec()
    out_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[OPENAPI] Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
