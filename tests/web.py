"""A client that calls the API the way the dashboard does on a local install."""

from urllib.parse import urljoin

from fastapi.testclient import TestClient

LOCAL = "http://127.0.0.1:8000"
BOT_TOKEN = "test-bot-token-not-a-real-one"
BOT = {"Authorization": f"Bearer {BOT_TOKEN}"}


class _Client(TestClient):
    def websocket_connect(self, url, subprotocols=None, **kwargs):
        # starlette dials "testserver" whatever the base url says
        base = str(self.base_url).replace("http", "ws", 1)
        return super().websocket_connect(urljoin(base, url), subprotocols, **kwargs)


def local_client(app, base_url: str = LOCAL, **kwargs) -> TestClient:
    headers = {"X-Bea-Request": "1", **kwargs.pop("headers", {})}
    return _Client(app, base_url=base_url, headers=headers, **kwargs)
