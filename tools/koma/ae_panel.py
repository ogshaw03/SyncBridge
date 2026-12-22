"""SyncBridge's own panel in After Effects, driven through its debug port (Chrome DevTools Protocol), for the checks.

    panel = Panel()                          # needs after_effects/.debug with this port (docs/VERIFICATION.md 6)
    panel.js("document.title")               # in the panel's page
    panel.host("app.version")                # ExtendScript in After Effects
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))

from syncbridge.client.ws import WebSocket       # noqa: E402

PORT = 8097


class Panel:
    def __init__(self, port: int = PORT):
        with urllib.request.urlopen("http://127.0.0.1:%d/json" % port, timeout=5) as reply:
            page = [t for t in json.load(reply) if t.get("webSocketDebuggerUrl")][0]
        self._ws = WebSocket.connect("127.0.0.1", port, "/" + page["webSocketDebuggerUrl"].split("/", 3)[3])
        self._id = 0

    def send(self, method: str, **params) -> dict:
        self._id += 1
        self._ws.send_text(json.dumps({"id": self._id, "method": method, "params": params}))
        while True:
            text = self._ws.recv()
            if text is None:
                raise RuntimeError("the panel closed the connection")
            reply = json.loads(text)
            if reply.get("id") == self._id:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]

    def js(self, expression: str):
        result = self.send("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(json.dumps(result["exceptionDetails"])[:500])
        return result["result"].get("value")

    def host(self, script: str):
        """The last value of an ExtendScript, as text."""
        wrapped = "(function () { try { return String(eval(%s)); } catch (e) { return 'ERROR ' + e + ' line ' + e.line; } }())"
        text = self.js("new Promise(function (done) { window.__adobe_cep__.evalScript(%s, done); })"
                       % json.dumps(wrapped % json.dumps(script)))
        if str(text).startswith("ERROR"):
            raise RuntimeError(text)
        return text

    def click(self, x: float, y: float) -> None:
        """A mouse click in the page, with the focus it brings."""
        for kind in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def close(self) -> None:
        self._ws.close()
