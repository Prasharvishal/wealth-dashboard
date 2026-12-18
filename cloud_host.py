"""Installable PWA gateway and independent notification worker for MAVI Vault.

The Streamlit application remains the single financial workspace. The gateway
adds the manifest, installation affordance and network-only private navigation.
"""

import argparse
import asyncio
from contextlib import suppress
import os
from pathlib import Path
import signal
import sys
import time
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web
from multidict import CIMultiDict

from pwa.icons import icon

ROOT = Path(__file__).resolve().parent
PREFIX = "/__mavi_pwa/"
ASSETS = {
    "manifest.webmanifest": "application/manifest+json",
    "sw.js": "application/javascript",
    "install.js": "application/javascript",
    "install.css": "text/css",
    "offline.html": "text/html",
}
HEAD = b"""
<link rel="manifest" href="/__mavi_pwa/manifest.webmanifest">
<link rel="apple-touch-icon" href="/__mavi_pwa/icon-192.png">
<meta name="theme-color" content="#0a121c">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="stylesheet" href="/__mavi_pwa/install.css">
<script defer src="/__mavi_pwa/install.js"></script>
"""
HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def filtered(headers, extra=()):
    banned = HOP_HEADERS | set(extra)
    for connection in headers.getall("Connection", []):
        banned.update(part.strip().lower() for part in connection.split(","))
    return CIMultiDict(
        (key, value) for key, value in headers.items() if key.lower() not in banned
    )


class Gateway:
    def __init__(self, upstream, preview=False):
        self.upstream = upstream
        self.preview = preview
        self.client = None
        self.last_worker_success = None
        self.icons = {f"icon-{size}.png": icon(size) for size in (192, 512)}

    def app(self):
        app = web.Application(client_max_size=200 * 1024**2)
        app.cleanup_ctx.append(self.session)
        app.router.add_get(PREFIX + "{name}", self.asset)
        app.router.add_route("*", "/{path:.*}", self.proxy)
        return app

    async def session(self, app):
        async with ClientSession(
            auto_decompress=False,
            timeout=ClientTimeout(total=None, connect=10, sock_read=90),
        ) as client:
            self.client = client
            yield

    async def asset(self, request):
        name = request.match_info["name"]
        if name == "healthz":
            try:
                async with self.client.get(
                    self.upstream + "/_stcore/health", timeout=5
                ) as response:
                    healthy = response.status == 200
            except Exception:
                healthy = False
            worker = (
                self.last_worker_success is not None
                and time.monotonic() - self.last_worker_success < 420
            )
            return web.Response(
                text="ok\n"
                if healthy and (self.preview or worker)
                else "unavailable\n",
                status=200 if healthy and (self.preview or worker) else 503,
                headers={"Cache-Control": "no-store"},
            )
        headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
        if name in self.icons:
            return web.Response(
                body=self.icons[name], content_type="image/png", headers=headers
            )
        if name not in ASSETS:
            raise web.HTTPNotFound()
        if name == "sw.js":
            headers["Service-Worker-Allowed"] = "/"
        return web.Response(
            body=(ROOT / "pwa" / name).read_bytes(),
            content_type=ASSETS[name],
            headers=headers,
        )

    def upstream_headers(self, request):
        headers = filtered(request.headers, {"accept-encoding", "content-length"})
        headers["Accept-Encoding"] = "identity"
        headers["X-Forwarded-Proto"] = "http" if self.preview else "https"
        headers["X-Forwarded-Host"] = request.host
        # The browser's Host, Origin and cookies reach Streamlit's existing
        # cross-origin and XSRF checks through the reverse proxy.
        return headers

    async def proxy(self, request):
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self.websocket(request)
        url = self.upstream + request.raw_path
        try:
            async with self.client.request(
                request.method,
                url,
                headers=self.upstream_headers(request),
                data=request.content if request.can_read_body else None,
                allow_redirects=False,
            ) as upstream:
                headers = filtered(upstream.headers)
                markup = (
                    request.method == "GET"
                    and upstream.status == 200
                    and "text/html" in upstream.headers.get("Content-Type", "")
                    and not upstream.headers.get("Content-Encoding")
                )
                if markup:
                    raw = await upstream.read()
                    if b"</head>" in raw:
                        raw = raw.replace(b"</head>", HEAD + b"</head>", 1)
                    headers.popall("Content-Length", None)
                    headers.popall("ETag", None)
                    headers["Cache-Control"] = "no-store"
                    return web.Response(body=raw, headers=headers)
                response = web.StreamResponse(status=upstream.status, headers=headers)
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(65536):
                    await response.write(chunk)
                await response.write_eof()
                return response
        except (OSError, asyncio.TimeoutError):
            raise web.HTTPServiceUnavailable(
                text="Vault is reconnecting. Please retry shortly."
            ) from None

    async def websocket(self, request):
        protocols = [
            p.strip()
            for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",")
            if p.strip()
        ]
        headers = self.upstream_headers(request)
        for key in tuple(headers):
            if key.lower().startswith("sec-websocket-"):
                headers.popall(key, None)
        async with self.client.ws_connect(
            self.upstream + request.raw_path,
            headers=headers,
            protocols=protocols,
            max_msg_size=200 * 1024**2,
            heartbeat=30,
        ) as backend:
            browser = web.WebSocketResponse(
                protocols=[backend.protocol] if backend.protocol else [],
                max_msg_size=200 * 1024**2,
                heartbeat=30,
            )
            await browser.prepare(request)

            async def pump(source, destination):
                async for message in source:
                    if message.type == WSMsgType.TEXT:
                        await destination.send_str(message.data)
                    elif message.type == WSMsgType.BINARY:
                        await destination.send_bytes(message.data)
                    elif message.type in (
                        WSMsgType.CLOSE,
                        WSMsgType.CLOSED,
                        WSMsgType.ERROR,
                    ):
                        break

            tasks = [
                asyncio.create_task(pump(browser, backend)),
                asyncio.create_task(pump(backend, browser)),
            ]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await browser.close()
            return browser


async def stop_process(process):
    if process.returncode is not None:
        return
    process.terminate()
    try:
        await asyncio.wait_for(process.wait(), 10)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()


async def worker_loop(gateway):
    environment = {**os.environ, "MAVI_VAULT_WORKER_MODE": "cloud"}
    while True:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            str(ROOT / "vault_agent_worker.py"),
            cwd=ROOT,
            env=environment,
        )
        try:
            result = await asyncio.wait_for(process.wait(), 110)
            if result == 0:
                gateway.last_worker_success = time.monotonic()
            else:
                print("Vault cloud worker check failed; it will retry.", flush=True)
        except asyncio.TimeoutError:
            await stop_process(process)
            print("Vault cloud worker timed out; it will retry.", flush=True)
        except asyncio.CancelledError:
            await stop_process(process)
            raise
        await asyncio.sleep(120)


async def run(args):
    url = os.environ.get("MAVI_VAULT_URL") or os.environ.get("RENDER_EXTERNAL_URL")
    if not args.preview:
        if not all(
            os.environ.get(name) for name in ("TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN")
        ):
            raise SystemExit(
                "Configure the existing private Turso database before starting Vault."
            )
        parsed = urlsplit(url or "")
        if parsed.scheme != "https" or not parsed.hostname or parsed.username:
            raise SystemExit("Set MAVI_VAULT_URL to the secure public Vault origin.")
        os.environ["MAVI_VAULT_URL"] = url
    else:
        parsed = urlsplit(f"http://127.0.0.1:{args.port}")
    streamlit = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "streamlit",
        "run",
        "app.py",
        "--server.address=127.0.0.1",
        f"--server.port={args.upstream_port}",
        "--server.headless=true",
        f"--browser.serverAddress={parsed.hostname}",
        f"--browser.serverPort={parsed.port or 443}",
        cwd=ROOT,
    )
    gateway = Gateway(f"http://127.0.0.1:{args.upstream_port}", args.preview)
    runner = web.AppRunner(gateway.app(), access_log=None)
    worker = None
    shutdown = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown.set)
    try:
        await runner.setup()
        site = web.TCPSite(
            runner, "127.0.0.1" if args.preview else args.bind, args.port
        )
        await site.start()
        if not args.preview:
            worker = asyncio.create_task(worker_loop(gateway))
        waiter = asyncio.create_task(shutdown.wait())
        child = asyncio.create_task(streamlit.wait())
        await asyncio.wait((waiter, child), return_when=asyncio.FIRST_COMPLETED)
        waiter.cancel()
        child.cancel()
        if streamlit.returncode is not None and not shutdown.is_set():
            raise SystemExit("Vault workspace stopped; restart required.")
    finally:
        if worker:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
        await runner.cleanup()
        await stop_process(streamlit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Local isolated preview; disables the notification worker.",
    )
    parser.add_argument("--bind", default=os.environ.get("MAVI_BIND", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 10000)))
    parser.add_argument("--upstream-port", type=int, default=8501)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
