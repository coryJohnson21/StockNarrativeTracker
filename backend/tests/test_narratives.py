import math

import pytest

from app.services.narratives import cosine_similarity, novelty_from_max_similarity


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
