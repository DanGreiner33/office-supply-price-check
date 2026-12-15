"""Shared test helpers. No test touches the network or a real key."""

from __future__ import annotations

import http.client
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAKE_KEY = "test-key-not-real-0000"


class FakeClock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeTransport:
    """Records calls; answers from a list of (status, data) or a function."""

    def __init__(self, responses=None, fn=None):
        self.responses = list(responses or [])
        self.fn = fn
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": dict(headers), "body": dict(body)})
        if self.fn:
            return self.fn(body)
        if not self.responses:
            return 200, {"shopping": []}
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def item(source, price, link=None, title="Copy Paper, Tape and Pens", delivery=None, **extra):
    d = {"title": title, "source": source, "price": price, "link": link}
    if delivery is not None:
        d["delivery"] = delivery
    d.update(extra)
    return d


class TempEnv:
    """Sets env vars for the duration of a test and gives a temp data dir."""

    def __init__(self, **env):
        self.env = env
        self.saved = {}
        self.tmp = None

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"OSC_DATA_DIR": self.tmp.name, "RAILWAY_VOLUME_MOUNT_PATH": None,
               "PRICE_LOOKUP_ENABLED": None, "SERPER_API_KEY": None}
        env.update(self.env)
        for k, v in env.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return Path(self.tmp.name)

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()


class RunningServer:
    def __init__(self, app):
        import server
        self.httpd = server.serve(app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
            h.setdefault("Origin", f"http://127.0.0.1:{self.port}")
        conn.request(method, path, body=data, headers=h)
        resp = conn.getresponse()
        raw = resp.read()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        return resp.status, hdrs, raw, parsed
