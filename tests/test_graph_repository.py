from src.graph_repository import (
    INCOMING_NEIGHBOR_QUERY,
    LEFT_TO_RIGHT_QUERY,
    NODE_QUERY,
    OUTGOING_NEIGHBOR_QUERY,
    PATH_QUERIES,
    validate_fixed_query,
)


def test_fixed_queries_are_parameterized_and_bounded():
    queries = [
        NODE_QUERY,
        OUTGOING_NEIGHBOR_QUERY,
        INCOMING_NEIGHBOR_QUERY,
        LEFT_TO_RIGHT_QUERY,
        *PATH_QUERIES.values(),
    ]
    for query in queries:
        validate_fixed_query(query)
        assert "LIMIT" in query
        assert "geohazard_kg_demo_v01" not in query
        assert "CONTAINS" not in query


def test_unbounded_path_and_writes_are_rejected():
    invalid = [
        "MATCH path=(a)-[*]-(b) RETURN path LIMIT 10",
        "MATCH path=(a)-[*1..]-(b) RETURN path LIMIT 10",
        "MATCH (n) DELETE n RETURN n LIMIT 10",
        "CALL db.labels() YIELD label RETURN label LIMIT 10",
    ]
    for query in invalid:
        try:
            validate_fixed_query(query)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Unsafe query was accepted: {query}")


def test_parent_category_is_not_used_to_infer_edges():
    combined = "\n".join(
        [
            NODE_QUERY,
            OUTGOING_NEIGHBOR_QUERY,
            INCOMING_NEIGHBOR_QUERY,
            LEFT_TO_RIGHT_QUERY,
            *PATH_QUERIES.values(),
        ]
    )
    assert "parent_category" not in combined

