"""Tests unitaires : DTOs Pydantic v2 et fusion RRF réelle du projet."""

import pytest
from pydantic import ValidationError

from backend.app.schemas.chat import CitationDTO, QueryRequest
from backend.retrieval.hybrid import rrf


@pytest.mark.parametrize("top_k", [1, 20])
def test_top_k_accepted_bounds(top_k):
    assert QueryRequest(prompt="Question valide", top_k=top_k).top_k == top_k


@pytest.mark.parametrize("top_k", [0, 21])
def test_top_k_rejected_bounds(top_k):
    with pytest.raises(ValidationError):
        QueryRequest(prompt="Question valide", top_k=top_k)


def test_citation_is_immutable():
    citation = CitationDTO(chunk_id="c", document_id="d", score=0.5, content_snippet="x")
    with pytest.raises(ValidationError):
        citation.score = 0.1


def test_rrf_order_and_scores():
    a, b, c, d = ({"chunk_id": name} for name in "abcd")
    fused = rrf([[a, b, c], [a, c, d]], k=60)
    assert [doc["chunk_id"] for doc in fused] == ["a", "c", "b", "d"]
    assert fused[0]["rrf_score"] == pytest.approx(2 / 61)
