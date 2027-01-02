# tests/conftest.py
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db_session
from app.core.dependencies import get_current_user
from app.auth.entities import UserEntity

# 1. Ephemeral In-Memory SQLite Database for Testing
# ':memory:' means the database lives purely in RAM and vanishes when tests end!
TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False
)

# 2. Fixture to initialize blank database tables before each test
@pytest_asyncio.fixture(scope="function")
async def db_session():
    # Build tables in RAM
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        
    async with TestingSessionLocal() as session:
        yield session
        
    # Drop tables after test completes
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

# 3. Fixture to create an asynchronous HTTP test client with Dependency Overrides
@pytest_asyncio.fixture
async def memory_store(monkeypatch):
    from app.ai.memory.semantic_store import open_memory_store
    from app.core.config import settings
    monkeypatch.setattr(settings, "AGENT_MEMORY_EMBEDDING_DIM", 3)
    async with open_memory_store(":memory:") as store:
        await store.setup()
        yield store

@pytest_asyncio.fixture(scope="function")
async def client(db_session, memory_store):
    # Override get_db_session to point to our test database!
    async def override_get_db_session():
        yield db_session
        
    app.dependency_overrides[get_db_session] = override_get_db_session
    from app.ai.router import get_agent_graph
    from app.ai.agent.graph import build_agent_graph
    from langgraph.checkpoint.memory import InMemorySaver
    graph = build_agent_graph(InMemorySaver(), store=memory_store)
    app.dependency_overrides[get_agent_graph] = lambda: graph
    
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
        
    app.dependency_overrides.clear()


@pytest_asyncio.fixture(scope="function")
async def admin_client(client):
    async def override_get_current_user():
        return UserEntity(
            email="admin@test.com",
            hashed_password="",
            is_admin=True,
        )

    app.dependency_overrides[get_current_user] = override_get_current_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


@pytest_asyncio.fixture(scope="function")
async def user_client(client):
    async def override_get_current_user():
        return UserEntity(
            email="user@test.com",
            hashed_password="",
            id=1,
        )

    app.dependency_overrides[get_current_user] = override_get_current_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


class FakeEmbeddingModel:
    """Deterministic model for tests; no model files, network or GPU required."""
    calls = 0

    def get_sentence_embedding_dimension(self):
        return 3

    def encode(self, texts, **kwargs):
        import numpy as np
        self.calls += 1

        def encode_one(text):
            text = text.lower()
            if any(word in text for word in ("coffee", "flask", "mug")):
                return [1., 0., 0.]
            if any(word in text for word in ("laptop", "computer")):
                return [0., 1., 0.]
            return [0., 0., 1.]

        if isinstance(texts, str):
            return np.array(encode_one(texts))
        return np.array([encode_one(text) for text in texts])


@pytest.fixture(autouse=True)
def test_semantic_index(monkeypatch):
    """Isolate the real vector store in RAM and inject deterministic embeddings."""
    from qdrant_client import QdrantClient
    from app.ai.indexing import product_index, vector_store

    client = QdrantClient(":memory:")
    index = product_index.QdrantSemanticIndex(FakeEmbeddingModel(), client)
    monkeypatch.setattr(product_index, "get_index", lambda: index)
    monkeypatch.setattr(vector_store, "get_vector_resources", lambda: index.resources)
    yield index
    client.close()


@pytest.fixture(autouse=True)
def scripted_agent_model(monkeypatch):
    from app.ai.agent import graph
    from tests.test_agent import FakeChatModel

    class TestModelFactory:
        def chat_model(self):
            return FakeChatModel()

    monkeypatch.setattr(graph, "OllamaClient", TestModelFactory)
