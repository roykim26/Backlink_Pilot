from __future__ import annotations

import asyncio
import socket
import ssl
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.discovery import http as http_module
from app.discovery.http import FetchError, fetch_public_url

PUBLIC_IP = "93.184.216.34"


def _settings(**overrides):
    base = {
        "secret_key": "test-secret-key-0123456789abcdefghijklmnopqrstuvwxyz",
        "internal_api_token": "test-internal-token-0123456789abcdefghijklmnopqrstuvwxyz",
        "database_url": "postgresql+psycopg://u:p@localhost:5432/test",
        "app_env": "test",
        "cookie_secure": False,
        "fetch_connect_timeout_seconds": 5,
    }
    base.update(overrides)
    return Settings(**base)


class RecordingTransport(httpx.AsyncBaseTransport):
    """真实路径的自定义 transport：不产生网络连接，只记录请求。"""

    def __init__(self, responses: list[httpx.Response]):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if self.responses else httpx.Response(200, text="ok")
        response.request = request
        return response


def _public_resolver(host: str, port: int) -> list[str]:
    async def resolve(_host: str, _port: int) -> list[str]:
        return [PUBLIC_IP]

    return resolve(None, 0) if False else resolve(host, port)


async def _resolve_public(host: str, port: int) -> list[str]:
    return [PUBLIC_IP]


def test_dns_precheck_pins_validated_ip_and_preserves_host_and_sni():
    transport = RecordingTransport([httpx.Response(200, text="hello")])

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            response = await fetch_public_url(
                "https://example.com:8443/path?q=1",
                client=client,
                settings=_settings(),
                resolver=_resolve_public,
            )
            return response

    response = asyncio.run(run())
    assert response.url == "https://example.com:8443/path?q=1"
    assert response.text == "hello"
    assert len(transport.requests) == 1
    sent = transport.requests[0]
    assert sent.url.host == PUBLIC_IP
    assert sent.url.port == 8443
    assert sent.url.path == "/path"
    assert sent.url.query == b"q=1"
    assert sent.headers["host"] == "example.com:8443"
    assert sent.extensions.get("sni_hostname") == "example.com"


def test_dns_rebinding_cannot_redirect_connection_to_another_ip(monkeypatch):
    """预检 DNS 返回 A，系统解析返回 B；实际连接必须只到已校验的 A。"""
    original_is_public = http_module.is_public_ip
    monkeypatch.setattr(http_module, "is_public_ip", lambda ip: original_is_public(ip) or str(ip) in {"127.0.0.1", "127.0.0.2"})

    resolver_calls: list[str] = []

    async def rebinding_resolver(host: str, port: int) -> list[str]:
        resolver_calls.append(host)
        return ["127.0.0.1"] if len(resolver_calls) == 1 else ["127.0.0.2"]

    # 若 HTTP 客户端重新查询系统 DNS，会拿到 127.0.0.2
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "rebind.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", port or 80))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    async def run():
        # 先占一个端口，在两个回环地址上监听同一端口
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        hits = {"127.0.0.1": 0, "127.0.0.2": 0}

        async def make_handler(ip: str):
            async def handle(reader, writer):
                hits[ip] += 1
                try:
                    await reader.read(2048)
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
                    await writer.drain()
                finally:
                    writer.close()

            return await asyncio.start_server(handle, ip, port)

        server_a = await make_handler("127.0.0.1")
        server_b = await make_handler("127.0.0.2")
        try:
            async with httpx.AsyncClient() as client:
                response = await fetch_public_url(
                    f"http://rebind.test:{port}/x",
                    client=client,
                    settings=_settings(),
                    resolver=rebinding_resolver,
                )
            return response, hits, list(resolver_calls)
        finally:
            server_a.close()
            server_b.close()
            await server_a.wait_closed()
            await server_b.wait_closed()

    response, hits, calls = asyncio.run(run())
    assert response.text == "ok"
    assert hits["127.0.0.1"] == 1, "连接应落在已校验并固定的 127.0.0.1"
    assert hits["127.0.0.2"] == 0, "不得重新解析域名后连到 127.0.0.2（DNS rebinding）"
    assert calls == ["rebind.test"], "每个重定向跳只解析一次，不得在连接阶段再解析"


def test_pinned_connection_does_not_resolve_hostname_via_system_dns(monkeypatch):
    """只有注入 resolver 能解析 pinned.test，系统 DNS 必须从未被查询。"""
    original_is_public = http_module.is_public_ip
    monkeypatch.setattr(http_module, "is_public_ip", lambda ip: original_is_public(ip) or str(ip) == "127.0.0.1")

    async def resolver(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "pinned.test":
            raise AssertionError("不得通过系统 DNS 重新解析 pinned.test")
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    async def run():
        seen = {"requests": 0, "host": None}

        async def handle(reader, writer):
            data = await reader.read(4096)
            seen["requests"] += 1
            text = data.decode("latin-1", errors="replace")
            for line in text.split("\r\n"):
                if line.lower().startswith("host:"):
                    seen["host"] = line.split(":", 1)[1].strip()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with httpx.AsyncClient() as client:
                response = await fetch_public_url(
                    f"http://pinned.test:{port}/x",
                    client=client,
                    settings=_settings(),
                    resolver=resolver,
                )
            return response, seen
        finally:
            server.close()
            await server.wait_closed()

    response, seen = asyncio.run(run())
    assert response.text == "ok"
    assert seen["requests"] == 1
    assert seen["host"].startswith("pinned.test")


def test_mixed_dns_records_with_private_ip_are_rejected():
    transport = RecordingTransport([httpx.Response(200, text="never")])

    async def mixed_resolver(host: str, port: int) -> list[str]:
        return [PUBLIC_IP, "10.0.0.5"]

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(FetchError) as exc:
                await fetch_public_url(
                    "https://mixed.example/x",
                    client=client,
                    settings=_settings(),
                    resolver=mixed_resolver,
                )
            return exc.value

    error = asyncio.run(run())
    assert error.code == "UNSAFE_HOST" and error.retryable is False
    assert transport.requests == []


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1/internal",
        "http://169.254.169.254/latest/meta-data",
        "http://100.100.100.200/latest/meta-data",
        "http://[::ffff:127.0.0.1]/x",
    ],
)
def test_redirect_to_private_ip_literal_is_blocked(location):
    transport = RecordingTransport([httpx.Response(302, headers={"location": location})])

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(FetchError) as exc:
                await fetch_public_url(
                    "https://example.com/start",
                    client=client,
                    settings=_settings(),
                    resolver=_resolve_public,
                )
            return exc.value

    error = asyncio.run(run())
    assert error.code == "UNSAFE_HOST"
    assert len(transport.requests) == 1


def test_redirect_hop_resolves_and_pins_each_hop_independently():
    first = httpx.Response(302, headers={"location": "https://hop2.test/final"})
    second = httpx.Response(200, text="final")
    transport = RecordingTransport([first, second])

    async def resolver(host: str, port: int) -> list[str]:
        if host == "hop2.test":
            return ["10.0.0.5"]
        return [PUBLIC_IP]

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(FetchError) as exc:
                await fetch_public_url(
                    "https://example.com/start",
                    client=client,
                    settings=_settings(),
                    resolver=resolver,
                )
            return exc.value

    error = asyncio.run(run())
    assert error.code == "UNSAFE_HOST"
    assert len(transport.requests) == 1
    sent = transport.requests[0]
    assert sent.url.host == PUBLIC_IP
    assert sent.headers["host"] == "example.com"


def test_redirect_hop_to_public_host_pins_second_hop_ip():
    first = httpx.Response(302, headers={"location": "https://hop2.test/final"})
    second = httpx.Response(200, text="final")
    transport = RecordingTransport([first, second])

    async def resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.35"] if host == "hop2.test" else [PUBLIC_IP]

    async def run():
        async with httpx.AsyncClient(transport=transport) as client:
            return await fetch_public_url(
                "https://example.com/start",
                client=client,
                settings=_settings(),
                resolver=resolver,
            )

    response = asyncio.run(run())
    assert response.text == "final"
    assert response.url == "https://hop2.test/final"
    assert len(transport.requests) == 2
    assert transport.requests[0].url.host == PUBLIC_IP
    assert transport.requests[1].url.host == "93.184.216.35"
    assert transport.requests[1].headers["host"] == "hop2.test"
    assert transport.requests[1].extensions.get("sni_hostname") == "hop2.test"


def test_falls_back_to_next_validated_ip_on_connect_error_without_reresolving():
    attempts: list[str] = []

    class FlakyTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            attempts.append(request.url.host)
            if len(attempts) == 1:
                raise httpx.ConnectError("first ip unreachable", request=request)
            response = httpx.Response(200, text="ok")
            response.request = request
            return response

    resolver_calls: list[str] = []

    async def resolver(host: str, port: int) -> list[str]:
        resolver_calls.append(host)
        return ["93.184.216.34", "93.184.216.35"]

    async def run():
        async with httpx.AsyncClient(transport=FlakyTransport()) as client:
            return await fetch_public_url(
                "https://example.com/x",
                client=client,
                settings=_settings(),
                resolver=resolver,
            )

    response = asyncio.run(run())
    assert response.text == "ok"
    assert attempts == ["93.184.216.34", "93.184.216.35"]
    assert resolver_calls == ["example.com"]


def test_real_tls_handshake_uses_original_hostname_for_sni_and_cert_verification(monkeypatch):
    """真实 TLS 握手：连接固定到已校验 IP，但 SNI 与证书主机名校验仍按原域名。"""
    original_is_public = http_module.is_public_ip
    monkeypatch.setattr(http_module, "is_public_ip", lambda ip: original_is_public(ip) or str(ip) == "127.0.0.1")
    tls_dir = Path(__file__).with_name("fixtures") / "tls"
    cert_path = tls_dir / "pinned.test.crt"
    key_path = tls_dir / "pinned.test.key"

    async def run():
        seen = {"sni": None, "requests": 0}
        server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

        def on_sni(_sslobj, server_name, _ctx):
            seen["sni"] = server_name
            return None

        server_ctx.sni_callback = on_sni

        async def handle(reader, writer):
            try:
                data = await reader.read(4096)
                if data:
                    seen["requests"] += 1
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
                    )
                    await writer.drain()
            except Exception:
                pass
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

        server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=server_ctx)
        port = server.sockets[0].getsockname()[1]

        async def resolver(host: str, port: int) -> list[str]:
            return ["127.0.0.1"]

        client_ctx = ssl.create_default_context(cafile=str(cert_path))
        try:
            async with httpx.AsyncClient(verify=client_ctx, trust_env=False) as client:
                response = await fetch_public_url(
                    f"https://pinned.test:{port}/x",
                    client=client,
                    settings=_settings(),
                    resolver=resolver,
                )
            return response, seen, port
        finally:
            server.close()
            await server.wait_closed()

    response, seen, port = asyncio.run(run())
    assert response.text == "ok"
    assert response.url == f"https://pinned.test:{port}/x"
    assert seen["sni"] == "pinned.test"
    assert seen["requests"] == 1
