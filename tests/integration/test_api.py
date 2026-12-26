import pytest
from httpx import ASGITransport, AsyncClient

from quantforge.api.app import create_app


@pytest.fixture
def app():
    return create_app()


@pytest.mark.asyncio
async def test_health(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_create_session_returns_id_and_ws_url(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/sessions", json={
            "symbols": ["AAPL"],
            "start": "2024-01-01",
            "end": "2024-01-10",
            "capital": 10000,
            "data_adapter": "synthetic",
        })
    assert resp.status_code == 200
    data = resp.json()
    assert "session_id" in data
    assert data["ws_url"].startswith("/sessions/")


@pytest.mark.asyncio
async def test_get_session(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create = await client.post("/sessions", json={
            "symbols": ["AAPL"], "start": "2024-01-01", "end": "2024-01-10",
            "capital": 10000, "data_adapter": "synthetic",
        })
        sid = create.json()["session_id"]
        resp = await client.get(f"/sessions/{sid}")
    assert resp.status_code == 200
    assert resp.json()["session_id"] == sid


@pytest.mark.asyncio
async def test_get_nonexistent_session_404(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/sessions/does-not-exist")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_delete_session(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create = await client.post("/sessions", json={
            "symbols": ["AAPL"], "start": "2024-01-01", "end": "2024-01-10",
            "capital": 10000, "data_adapter": "synthetic",
        })
        sid = create.json()["session_id"]
        resp = await client.delete(f"/sessions/{sid}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] == sid


@pytest.mark.asyncio
async def test_portfolio_endpoint(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create = await client.post("/sessions", json={
            "symbols": ["AAPL"], "start": "2024-01-01", "end": "2024-01-10",
            "capital": 10000, "data_adapter": "synthetic",
        })
        sid = create.json()["session_id"]
        resp = await client.get(f"/sessions/{sid}/portfolio")
    assert resp.status_code == 200
    assert "equity" in resp.json()


def test_rejected_order_stream_and_report(app):
    from fastapi.testclient import TestClient

    from quantforge.adapters.synthetic import SyntheticAdapter
    from quantforge.core.models import Order, OrderSide, SessionConfig

    config = SessionConfig(symbols=["X"], start="2024-01-01", end="2024-01-02")
    session = app.state.session_manager.create(config, SyntheticAdapter(num_bars=1))
    order = Order(symbol="X", side=OrderSide.SELL, qty=1)
    session.submit_order(order)
    with TestClient(app) as client:
        client.portal.call(session.run)
        with client.websocket_connect(f"/sessions/{session.session_id}/stream") as ws:
            events = []
            while not events or events[-1]["type"] != "SESSION_END":
                events.append(ws.receive_json())
        errors = [e["data"] for e in events if e["type"] == "ERROR"]
        assert errors == client.get(f"/sessions/{session.session_id}/report").json()["rejections"]
        assert errors[0]["order_id"] == order.order_id
        assert all(e["type"] != "FILL" for e in events)
