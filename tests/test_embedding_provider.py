import json
from unittest.mock import patch, MagicMock

import pytest

from app.ai.embeddings import cosine_similarity, EmbeddingProviderError
from app.ai.providers.fake_embedding_provider import FakeEmbeddingProvider, DIMENSIONS
from app.ai.providers.voyage_embedding_provider import VoyageEmbeddingProvider, DEFAULT_MODEL


def test_cosine_similarity_identical_vectors():
    v = [1.0, 2.0, 3.0]
    assert cosine_similarity(v, v) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal_vectors():
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_similarity_opposite_vectors():
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)


def test_cosine_similarity_empty_vectors_returns_zero():
    assert cosine_similarity([], [1.0, 2.0]) == 0.0
    assert cosine_similarity([1.0], []) == 0.0


def test_cosine_similarity_mismatched_length_returns_zero():
    assert cosine_similarity([1.0, 2.0], [1.0, 2.0, 3.0]) == 0.0


def test_cosine_similarity_zero_vector_returns_zero():
    assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_fake_provider_dimension_consistency():
    provider = FakeEmbeddingProvider()
    v1 = provider.embed("hello world")
    v2 = provider.embed("a completely different sentence entirely")
    assert len(v1) == DIMENSIONS
    assert len(v2) == DIMENSIONS


def test_fake_provider_deterministic_for_same_text():
    provider = FakeEmbeddingProvider()
    assert provider.embed("I prefer backend development.") == provider.embed("I prefer backend development.")


def test_fake_provider_explicit_vectors_override_topic_buckets():
    custom = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    provider = FakeEmbeddingProvider(vectors={"special text": custom})
    assert provider.embed("special text") == custom


def test_fake_provider_raises_when_configured_to():
    provider = FakeEmbeddingProvider(raise_error=True)
    with pytest.raises(EmbeddingProviderError):
        provider.embed("anything")


def test_fake_provider_tracks_calls():
    provider = FakeEmbeddingProvider()
    provider.embed("first")
    provider.embed("second")
    assert provider.embed_calls == ["first", "second"]


def test_fake_provider_same_topic_texts_are_similar():
    provider = FakeEmbeddingProvider()
    v1 = provider.embed("I prefer backend development.")
    v2 = provider.embed("Backend tarafına yoğunlaşmalıyım.")
    assert cosine_similarity(v1, v2) > 0.9


def test_fake_provider_different_topic_texts_are_dissimilar():
    provider = FakeEmbeddingProvider()
    v1 = provider.embed("I prefer backend development.")
    v2 = provider.embed("I ate pasta today.")
    assert cosine_similarity(v1, v2) < 0.5


def test_voyage_provider_requires_api_key():
    with pytest.raises(EmbeddingProviderError):
        VoyageEmbeddingProvider(api_key="")


def test_voyage_provider_default_model():
    provider = VoyageEmbeddingProvider(api_key="sk-fake-test-key")
    assert provider.model == DEFAULT_MODEL


def _mock_voyage_response(embedding):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({"data": [{"embedding": embedding}]}).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None
    return mock_resp


def test_voyage_provider_parses_successful_response():
    provider = VoyageEmbeddingProvider(api_key="sk-fake-test-key")
    fake_embedding = [0.1, 0.2, 0.3]

    with patch("app.ai.providers.voyage_embedding_provider.urllib.request.urlopen", return_value=_mock_voyage_response(fake_embedding)):
        result = provider.embed("test text")

    assert result == fake_embedding


def test_voyage_provider_sends_correct_request_shape():
    provider = VoyageEmbeddingProvider(api_key="sk-fake-test-key", model="voyage-3.5-lite")
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_voyage_response([0.1, 0.2])

    with patch("app.ai.providers.voyage_embedding_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        provider.embed("hello")

    assert captured["url"] == "https://api.voyageai.com/v1/embeddings"
    assert captured["body"]["input"] == ["hello"]
    assert captured["body"]["model"] == "voyage-3.5-lite"
    assert "Authorization" in captured["headers"]
    assert "sk-fake-test-key" in captured["headers"]["Authorization"]


def test_voyage_provider_handles_malformed_response():
    provider = VoyageEmbeddingProvider(api_key="sk-fake-test-key")
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({"unexpected": "shape"}).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None

    with patch("app.ai.providers.voyage_embedding_provider.urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(EmbeddingProviderError):
            provider.embed("test")


def test_voyage_provider_handles_network_error():
    import urllib.error

    provider = VoyageEmbeddingProvider(api_key="sk-fake-test-key")

    with patch(
        "app.ai.providers.voyage_embedding_provider.urllib.request.urlopen",
        side_effect=urllib.error.URLError("no route to host"),
    ):
        with pytest.raises(EmbeddingProviderError):
            provider.embed("test")


def test_voyage_provider_handles_http_error():
    import urllib.error

    provider = VoyageEmbeddingProvider(api_key="sk-invalid-test-key")

    http_error = urllib.error.HTTPError(
        url="https://api.voyageai.com/v1/embeddings", code=401, msg="Unauthorized",
        hdrs=None, fp=MagicMock(read=lambda: b'{"error": "invalid api key"}'),
    )

    with patch("app.ai.providers.voyage_embedding_provider.urllib.request.urlopen", side_effect=http_error):
        with pytest.raises(EmbeddingProviderError) as exc_info:
            provider.embed("test")

    assert "401" in str(exc_info.value)
