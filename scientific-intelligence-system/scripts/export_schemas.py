"""Export the primary contracts as JSON Schema for non-Python consumers.

Usage:  python scripts/export_schemas.py [output_dir]
Default output: packages/contracts/jsonschema/
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sis.contracts import PRIMARY_CONTRACTS, SCHEMA_VERSION  # noqa: E402


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "packages/contracts/jsonschema"
    target.mkdir(parents=True, exist_ok=True)
    index: dict[str, str] = {}
    for contract in PRIMARY_CONTRACTS:
        name = contract.__name__
        path = target / f"{name}.schema.json"
        schema = contract.model_json_schema()
        schema["$id"] = f"https://sis.local/schemas/{SCHEMA_VERSION}/{name}.schema.json"
        path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        index[name] = path.name
    (target / "index.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "contracts": index}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"exported {len(index)} schemas (schema version {SCHEMA_VERSION}) to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
