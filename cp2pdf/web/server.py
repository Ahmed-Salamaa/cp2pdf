"""Threaded HTTP/1.1 keep-alive stdlib WSGI server runner for local & standalone hosting."""

from __future__ import annotations

import socketserver
import threading
import webbrowser
from typing import Optional
from wsgiref.simple_server import WSGIRequestHandler, make_server

from cp2pdf import __version__
from cp2pdf.env import get_app_env, is_dev_mode
from cp2pdf.web.app import create_app


class ThreadingWSGIServer(socketserver.ThreadingMixIn, make_server.__globals__["WSGIServer"]):
    daemon_threads = True
    allow_reuse_address = True


class _KeepAliveHandler(WSGIRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        # Skip noisy per-poll job status logs so terminal I/O stays fast
        msg = format % args
        if "GET /api/jobs/" in msg and " 200 " in msg:
            return
        if is_dev_mode() or not msg.startswith('"GET /static/'):
            print(f"[web:{get_app_env()}] {self.address_string()} - {msg}")


def run_web_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    data_dir: Optional[str] = None,
    open_browser: bool = False,
) -> None:
    app = create_app(data_dir=data_dir)
    httpd = make_server(host, port, app, server_class=ThreadingWSGIServer, handler_class=_KeepAliveHandler)
    url = f"http://{host}:{port}"
    print(f"CP2PDF v{__version__} Web Studio [{get_app_env()}] running at {url}")
    print("Press Ctrl+C to stop.")

    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down web server...")
    finally:
        httpd.server_close()
