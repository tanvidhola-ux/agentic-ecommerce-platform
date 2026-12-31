"""Evaluation authentication uses the existing API without changing security."""
import httpx
import pytest

from evaluation.evaluate_document_rag import EvaluationSession


@pytest.mark.asyncio
async def test_login_refresh_retries_and_keeps_new_token():
    requests = []

    def handler(request):
        requests.append((request.url.path, request.headers.get("authorization")))
        if request.url.path.endswith("/login"):
            assert b"username=dev%40example.com" in request.content
            return httpx.Response(200, json={"access_token": "old"}, headers={
                "Set-Cookie": "refresh_token=test-cookie; Path=/api/v1/auth; HttpOnly"
            })
        if request.url.path.endswith("/refresh"):
            assert "refresh_token=test-cookie" in request.headers["cookie"]
            return httpx.Response(200, json={"access_token": "new"})
        if request.url.path.endswith("/logout"):
            assert "refresh_token=test-cookie" in request.headers["cookie"]
            return httpx.Response(200, json={})
        assert "refresh_token" not in request.headers.get("cookie", "")
        if request.headers["authorization"] == "Bearer old":
            return httpx.Response(401)
        return httpx.Response(200, json={"answer": "ok"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        session = EvaluationSession(client, "http://test")
        await session.login("dev@example.com", "dummy")
        result, latency = await session.ask("Question 1")
        assert result == {"answer": "ok"}
        assert latency >= 0
        await session.ask("Question 2")
        await session.logout()
        assert session.token is None

    assert requests == [
        ("/api/v1/auth/login", None),
        ("/api/v1/ai/document-rag", "Bearer old"),
        ("/api/v1/auth/refresh", None),
        ("/api/v1/ai/document-rag", "Bearer new"),
        ("/api/v1/ai/document-rag", "Bearer new"),
        ("/api/v1/auth/logout", None),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("status,logged_in,expected_refreshes", [
    (401, True, 1), (401, False, 0), (503, True, 0),
])
async def test_retry_is_bounded_and_only_for_authenticated_401(status, logged_in, expected_refreshes):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/refresh"):
            return httpx.Response(200, json={"access_token": "new"})
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        session = EvaluationSession(client, "http://test", "old")
        session.logged_in = logged_in
        with pytest.raises(httpx.HTTPStatusError) as error:
            await session.ask("Question")
        assert error.value.response.status_code == status

    assert paths.count("/api/v1/auth/refresh") == expected_refreshes
    assert paths.count("/api/v1/ai/document-rag") == 1 + expected_refreshes
