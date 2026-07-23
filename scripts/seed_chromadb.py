#!/usr/bin/env python3
"""Synchronize the independent entity dictionary to this project's ChromaDB."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from src.entity_retriever import ChromaEntityRetriever, EmbeddingClient  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="同步实体词典到 ChromaDB")
    parser.add_argument(
        "--sync",
        action="store_true",
        help="删除源实体词典中已经移除的向量记录",
    )
    args = parser.parse_args()
    retriever = ChromaEntityRetriever(EmbeddingClient())
    try:
        result = retriever.seed(sync=args.sync)
        print(
            "Entity dictionary: "
            f"source={result['source']}, "
            f"deleted={result['deleted']}, "
            f"collection={result['collection']}"
        )
    finally:
        retriever.close()


if __name__ == "__main__":
    main()
