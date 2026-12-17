from app.core.config import settings


async def test_health_returns_the_api_envelope(client):
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "message": "Server is running",
        "data": {"status": "ok", "environment": settings.NODE_ENV},
    }


async def test_health_is_the_only_api_route(client):
    schema = (await client.get("/api-docs.json")).json()

    assert list(schema["paths"]) == ["/api/v1/health"]
