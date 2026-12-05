import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport


@pytest_asyncio.fixture
async def client():
    """Test client with mocked DB and Redis."""
    with (
        patch("app.database.init_db", new_callable=AsyncMock),
        patch("app.services.queue_service.get_redis") as mock_redis_factory,
        patch("app.services.queue_service._redis_client"),
    ):
        mock_redis = AsyncMock()
        mock_redis.ping = AsyncMock(return_value=True)
        mock_redis.zadd = AsyncMock(return_value=1)
        mock_redis.hset = AsyncMock()
        mock_redis.publish = AsyncMock(return_value=1)
        mock_pubsub = MagicMock()
        mock_pubsub.subscribe = AsyncMock()
        mock_pubsub.unsubscribe = AsyncMock()
        mock_pubsub.aclose = AsyncMock()

        async def _empty_listen():
            if False:
                yield {}

        mock_pubsub.listen = _empty_listen
        mock_redis.pubsub = MagicMock(return_value=mock_pubsub)

        async def _empty_scan_iter(pattern):
            if False:
                yield ""

        mock_redis.scan_iter = _empty_scan_iter
        mock_redis_factory.return_value = mock_redis

        from app.main import app
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_endpoint(client):
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "active_workers" in data


@pytest.mark.asyncio
async def test_unauthenticated_job_list_returns_401(client):
    response = await client.get("/jobs")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_unauthenticated_dlq_returns_401(client):
    response = await client.get("/jobs/dead-letter")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_unauthenticated_task_create_returns_401(client):
    response = await client.post("/tasks", json={"name": "test", "task_type": "CUSTOM", "payload": {}})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_register_creates_user(client):
    from app.database import get_db
    from app.main import app
    from app.models.user import User

    fake_user = User(
        id=uuid.uuid4(),
        email="newuser@example.com",
        hashed_password="hashed",
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )

    mock_session = AsyncMock()
    mock_session.add = MagicMock()

    async def _override_get_db():
        yield mock_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with patch("app.services.auth_service.register_user", new_callable=AsyncMock, return_value=fake_user):
            response = await client.post(
                "/auth/register",
                json={"email": "newuser@example.com", "password": "securepass123"},
            )
            assert response.status_code == 201
            data = response.json()
            assert data["user"]["email"] == "newuser@example.com"
            assert "access_token" in data
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_login_with_wrong_password_returns_401(client):
    from app.database import get_db
    from app.main import app

    mock_session = AsyncMock()

    async def _override_get_db():
        yield mock_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with patch("app.services.auth_service.authenticate_user", new_callable=AsyncMock, return_value=None):
            response = await client.post("/auth/login", json={"email": "x@x.com", "password": "wrongpass"})
            assert response.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_job_submit_requires_auth(client):
    response = await client.post("/jobs", json={"task_id": str(uuid.uuid4()), "priority": 5})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_metrics_summary_requires_auth(client):
    response = await client.get("/metrics/summary")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_worker_health_requires_auth(client):
    response = await client.get("/metrics/worker-health")
    assert response.status_code == 401


def test_webhook_ssrf_blocks_internal_hosts():
    from app.services.webhook_service import validate_webhook_url, sign_payload

    for bad_url in [
        "http://localhost:8000/hook",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/internal",
        "ftp://example.com/file",
    ]:
        with pytest.raises(ValueError):
            validate_webhook_url(bad_url)

    callback = "https://example.com/webhook"
    with patch("app.services.webhook_service.settings.WEBHOOK_URLS", callback):
        with pytest.raises(ValueError):
            validate_webhook_url("https://example.com/other")
        with patch("socket.getaddrinfo", return_value=[(None, None, None, "", ("93.184.216.34", 443))]):
            assert validate_webhook_url(callback) == callback
    sig = sign_payload(b'{"event":"job.completed"}')
    assert sig.startswith("sha256=")
    assert len(sig) == 71


def test_ws_auth_helper_rejects_missing_or_invalid_token():
    from app.routers.ws import _authenticate_ws
    from app.services.auth_service import create_access_token

    assert _authenticate_ws(None) is None
    assert _authenticate_ws("not-a-jwt") is None
    token = create_access_token("user-123")
    assert _authenticate_ws(token) == "user-123"
