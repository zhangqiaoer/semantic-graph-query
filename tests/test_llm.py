"""Measure real retrieval-planner LLM latency without other pipeline stages.

This module is intentionally executable as a standalone diagnostic instead of a
normal pytest case: every measured run calls the configured external LLM API.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import statistics
import time
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import Config
from src.entity_type_resolver import EntityTypeResolver
from src.llm_client import (
    PlannerLLM,
    create_backup_planner,
    create_primary_planner,
)
from src.relation_resolver import RelationResolver
from src.retrieval_plan_parser import parse_semantic_extraction


DEFAULT_QUESTION = "哪些因素可能诱发滑坡？"


@dataclass(frozen=True)
class Measurement:
    run_number: int
    duration_ms: float
    raw_response: str


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("value must be at least 1")
    return parsed


def _non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must not be negative")
    return parsed


def _percentile(values: list[float], percentile: float) -> float:
    """Return a nearest-rank percentile that also works for small samples."""

    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def _planner(name: str) -> PlannerLLM:
    if name == "primary":
        return create_primary_planner()
    planner = create_backup_planner()
    if planner is None:
        raise RuntimeError("backup planner is not configured")
    return planner


def measure_llm(
    *,
    question: str,
    runs: int,
    warmup_runs: int,
    planner_name: str,
) -> list[Measurement]:
    Config.validate()
    planner = _planner(planner_name)
    entity_types = EntityTypeResolver(
        Config.ENTITY_TYPE_DEFINITIONS_PATH
    ).prompt_text()
    relations = RelationResolver(Config.RELATION_DEFINITIONS_PATH).prompt_text()

    print("=== Retrieval planner LLM latency test ===")
    print(f"planner: {planner_name}")
    print(f"model: {planner.model_name}")
    print(f"question: {question}")
    print(f"warmup_runs: {warmup_runs}")
    print(f"measured_runs: {runs}")

    for index in range(warmup_runs):
        started = time.perf_counter()
        raw = planner.extract_semantics(question, entity_types, relations)
        parse_semantic_extraction(raw)
        duration_ms = (time.perf_counter() - started) * 1000
        print(f"warmup {index + 1}/{warmup_runs}: {duration_ms:.2f} ms")

    measurements: list[Measurement] = []
    for index in range(runs):
        started = time.perf_counter()
        raw = planner.extract_semantics(question, entity_types, relations)
        duration_ms = (time.perf_counter() - started) * 1000

        # Validate outside the measured interval so planner_ms remains an LLM-only
        # measurement while malformed responses still fail the diagnostic.
        extraction = parse_semantic_extraction(raw)
        measurement = Measurement(
            run_number=index + 1,
            duration_ms=duration_ms,
            raw_response=raw,
        )
        measurements.append(measurement)
        print(
            f"run {measurement.run_number}/{runs}: "
            f"{measurement.duration_ms:.2f} ms | "
            f"entities={extraction.entities} | "
            f"relations={extraction.relations} | "
            f"keywords={extraction.keywords}"
        )

    return measurements


def print_summary(measurements: list[Measurement]) -> None:
    durations = [item.duration_ms for item in measurements]
    print("=== Summary ===")
    print(f"min_ms: {min(durations):.2f}")
    print(f"mean_ms: {statistics.fmean(durations):.2f}")
    print(f"median_ms: {statistics.median(durations):.2f}")
    print(f"p90_ms: {_percentile(durations, 0.90):.2f}")
    print(f"max_ms: {max(durations):.2f}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure only the real semantic-extraction LLM call latency."
    )
    parser.add_argument(
        "--question",
        default=os.getenv("LLM_TEST_QUESTION", DEFAULT_QUESTION),
        help="Question sent to the retrieval planner.",
    )
    parser.add_argument(
        "--runs",
        type=_positive_int,
        default=int(os.getenv("LLM_TEST_RUNS", "3")),
        help="Number of measured API calls (default: 3).",
    )
    parser.add_argument(
        "--warmup-runs",
        type=_non_negative_int,
        default=int(os.getenv("LLM_TEST_WARMUP_RUNS", "0")),
        help="Unmeasured warm-up API calls (default: 0).",
    )
    parser.add_argument(
        "--planner",
        choices=("primary", "backup"),
        default=os.getenv("LLM_TEST_PLANNER", "primary"),
        help="Planner configuration to test (default: primary).",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    measurements = measure_llm(
        question=args.question.strip(),
        runs=args.runs,
        warmup_runs=args.warmup_runs,
        planner_name=args.planner,
    )
    print_summary(measurements)


if __name__ == "__main__":
    main()
