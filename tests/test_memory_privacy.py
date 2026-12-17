import pytest

from app.database.db import make_session_factory, init_db
from app.services.memory_service import MemoryService
from app.memory.models import InvalidMemoryError
from app.memory.privacy import looks_like_secret
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.services.conversation_service import ConversationService
from app.services.lumi_service import LumiService
from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider


@pytest.fixture
def service(tmp_path):
    db_path = tmp_path / "test_privacy.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield MemoryService(session)
    session_factory.remove()


def test_api_key_shaped_string_detected():
    assert looks_like_secret("my key is sk-ant-api03-abcdefghijklmnopqrstuvwx") is True


def test_labeled_password_detected():
    assert looks_like_secret("password: hunter2fake") is True
    assert looks_like_secret("şifre: gizliParola123") is True


def test_labeled_api_key_detected():
    assert looks_like_secret("api_key=aB3xK9pQmN7vLz2Y") is True


def test_bearer_token_detected():
    assert looks_like_secret("use header Bearer aZ9kP3qR7mN2vXcL8jH4") is True


def test_high_entropy_unlabeled_token_detected():
    assert looks_like_secret("here is the value aB3xK9pQmN7vLz2YtR5wQe1abc") is True


def test_legitimate_long_sentence_not_rejected():
    """The exact false positive found and fixed during development —
    long ordinary content must not trip the guard."""
    long_text = "The user's goal: " + ("this is a perfectly ordinary long sentence about career plans " * 3)
    assert looks_like_secret(long_text) is False


def test_repeated_character_string_not_rejected():
    assert looks_like_secret("x" * 100) is False


def test_ordinary_preference_statement_not_rejected():
    assert looks_like_secret("The user prefers backend development over frontend development work") is False


def test_turkish_sentence_not_rejected():
    assert looks_like_secret("Kullanıcı arka uç geliştirmeyi tercih ediyor ve İngilizce öğrenmek istiyor") is False


def test_create_memory_rejects_secret_like_content(service):
    with pytest.raises(InvalidMemoryError):
        service.create_memory("api_key=aB3xK9pQmN7vLz2Y", "semantic")


def test_rejected_memory_is_not_persisted(service):
    try:
        service.create_memory("password: superSecret123", "semantic")
    except InvalidMemoryError:
        pass
    assert service.list_memories() == []


def test_update_memory_also_rejects_secret_like_content(service):
    memory = service.create_memory("The user likes tea", "preference")
    with pytest.raises(InvalidMemoryError):
        service.update_memory(memory.id, content="api_key=aB3xK9pQmN7vLz2Y")


def test_legitimate_memory_creation_still_works_normally(service):
    memory = service.create_memory("The user prefers backend development", "preference")
    assert memory.id is not None


@pytest.fixture
def orchestrator_services(tmp_path):
    db_path = tmp_path / "test_privacy_orchestrator.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
    }
    session_factory.remove()


def test_secret_like_message_does_not_crash_conversation(orchestrator_services):
    """If a message that superficially looks 'rememberable' also happens
    to contain something secret-shaped, the conversation must continue
    normally — no memory gets created, but the reply still comes through."""
    fake = FakeAIProvider(response=LumiAIResponse(message="Got it!"))
    orchestrator = ConversationOrchestrator(
        conversation_service=orchestrator_services["conversation"],
        memory_service=orchestrator_services["memory"],
        lumi_service=orchestrator_services["lumi"],
        primary_provider=fake,
        fallback_provider=DeterministicFallbackProvider(),
    )

    result = orchestrator.handle_message("Remember that my api_key=aB3xK9pQmN7vLz2Y")

    assert result.message == "Got it!"
    assert result.created_memories == []
