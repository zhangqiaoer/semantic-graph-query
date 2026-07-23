"""Run a small read-only integration check against the configured Neo4j."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.graph_repository import GraphRepository  # noqa: E402


def main() -> None:
    repository = GraphRepository()
    try:
        entity = repository.get_entity("灾害-003")
        neighborhood = repository.get_neighborhood("灾害-003")
        direct_pair = repository.get_direct_relations("环境-031", "灾害-003")
        result = {
            "entity_records": len(entity.records),
            "neighborhood_records": sum(len(item.records) for item in neighborhood),
            "direct_pair_records": sum(len(item.records) for item in direct_pair),
        }
        print(json.dumps(result, ensure_ascii=False))
    finally:
        repository.close()


if __name__ == "__main__":
    main()
