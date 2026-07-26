#!/usr/bin/env python3
"""Tiny local server for the workmap desk UI."""
from __future__ import annotations

import json
import sys
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

SHARE = Path(__file__).resolve().parent
STATIC = SHARE / "static"
sys.path.insert(0, str(SHARE))

import core  # noqa: E402

PORT = int(__import__("os").environ.get("WORKMAP_PORT", "8732"))
HOST = "127.0.0.1"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def log_message(self, fmt, *args):
        # quiet — only errors
        if args and str(args[0]).startswith("5"):
            super().log_message(fmt, *args)

    def _json(self, code: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode())
        except Exception:
            return {}

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            try:
                self._json(200, core.snapshot())
            except Exception as e:
                self._json(500, {"error": str(e)})
            return
        if path in ("/", ""):
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        data = self._read_json()
        try:
            if path == "/api/gather":
                name = data.get("project")
                projects = core.build_projects()
                hit = next((p for p in projects if p.name == name), None)
                if not hit:
                    return self._json(404, {"error": "project not found"})
                core.gather_windows(hit.window_ids)
                return self._json(200, {"ok": True, "windows": hit.window_ids})

            if path == "/api/focus":
                if data.get("window_id") is not None:
                    core.focus_window(int(data["window_id"]))
                    return self._json(200, {"ok": True})
                name = data.get("project")
                projects = core.build_projects()
                hit = next((p for p in projects if p.name == name), None)
                if not hit or not hit.window_ids:
                    return self._json(404, {"error": "no windows"})
                core.focus_project(hit)
                return self._json(200, {"ok": True})

            if path == "/api/theme":
                name = data.get("project")
                profile = data.get("profile")
                if not name or not profile:
                    return self._json(400, {"error": "project and profile required"})
                hit = core.set_project_profile(name, profile, apply=True)
                if not hit:
                    # still saved; project may have no live sessions
                    return self._json(200, {"ok": True, "saved": True})
                return self._json(200, {"ok": True, "windows": hit.window_ids, "profile": profile})

            self._json(404, {"error": "unknown endpoint"})
        except Exception as e:
            self._json(500, {"error": str(e)})


def port_in_use() -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex((HOST, PORT)) == 0


def main():
    url = f"http://{HOST}:{PORT}/"
    if port_in_use():
        print(f"workmap already running → {url}")
        webbrowser.open(url)
        return

    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"workmap desk → {url}", flush=True)
    print("leave this running; close with Ctrl-C", flush=True)
    threading.Timer(0.35, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye", flush=True)
        httpd.shutdown()


if __name__ == "__main__":
    main()
