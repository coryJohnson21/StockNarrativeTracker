import asyncio
import math
import uuid
from datetime import datetime

import pytest

from app.services.narratives import cosine_similarity, novelty_from_max_similarity, prior_max_similarity


def _unit(*coords):
    n = math.sqrt(sum(c * c for c in coords))
    return [c / n for c in coords]


def test_cosine_similarity_basics():
    assert cosine_similarity([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine_similarity([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine_similarity([1, 0], [-1, 0]) == pytest.approx(-1.0)
    assert cosine_similarity([3, 0], [1, 0]) == pytest.approx(1.0)  # scale invariant
    assert cosine_similarity([0, 0], [1, 0]) == 0.0


@pytest.mark.parametrize(
    "max_sim, expected",
    [
        (None, None),
        (1.0, 0.0),
        (0.9, 0.1),
        (0.4, 0.6),
        (-0.2, 1.0),   # anti-similar still caps at fully novel
        (1.3, 0.0),    # float noise above 1 clamps
    ],
)
def test_novelty_from_max_similarity(max_sim, expected):
    result = novelty_from_max_similarity(max_sim)
    assert result == expected if expected is None else result == pytest.approx(expected)


class _FakeDB:
    """Records the statement and returns one scalar."""

    def __init__(self, value):
        self.value = value
        self.statements = []

    async def execute(self, stmt):
        self.statements.append(stmt)
        return self

    def scalar(self):
        return self.value


@pytest.mark.parametrize("value, expected", [(0.75, 0.75), (None, None)])
def test_prior_max_similarity_queries_scored_sources(value, expected):
    db = _FakeDB(value)
    result = asyncio.run(
        prior_max_similarity(db, uuid.UUID(int=1), uuid.UUID(int=2), datetime(2026, 12, 1), [0.0] * 1536)
    )
    assert result == expected
    sql = str(db.statements[0].compile()).lower()
    assert "join sources on stock_mentions.source_id = sources.id" in sql
    assert "sources.type" in sql  # untracked source types don't count as prior coverage
