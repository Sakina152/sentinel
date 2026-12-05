import pytest

from sentinel.db import safe_db_url
from sentinel.retrieval.fusion import rrf_fuse


def test_item_ranked_well_by_both_lists_wins():
    fused = rrf_fuse([["a", "b", "c"], ["b", "d", "a"]])
    assert [item for item, _ in fused][:2] == ["b", "a"]


def test_rrf_score_formula():
    (item, score), = rrf_fuse([["x"]], k=60)
    assert item == "x" and score == pytest.approx(1 / 61)


def test_item_in_one_list_still_included():
    items = [i for i, _ in rrf_fuse([["a"], ["z"]])]
    assert set(items) == {"a", "z"}


def test_empty_lists():
    assert rrf_fuse([[], []]) == []


def test_ties_are_deterministic():
    assert rrf_fuse([["b"], ["a"]]) == rrf_fuse([["b"], ["a"]])
    assert [i for i, _ in rrf_fuse([["b"], ["a"]])] == ["a", "b"]


@pytest.mark.parametrize("url, expected", [
    ("postgresql://postgres:p@ss@db.x.co:5432/postgres",
     "postgresql://postgres:p%40ss@db.x.co:5432/postgres"),
    ("postgresql://postgres:p%40ss@db.x.co:5432/postgres",  # already encoded: unchanged
     "postgresql://postgres:p%40ss@db.x.co:5432/postgres"),
    ("postgresql://postgres:a/b:c#d@db.x.co/postgres",
     "postgresql://postgres:a%2Fb%3Ac%23d@db.x.co/postgres"),
    ("postgresql://db.x.co/postgres", "postgresql://db.x.co/postgres"),  # no credentials
])
def test_safe_db_url_encodes_password(url, expected):
    assert safe_db_url(url) == expected
