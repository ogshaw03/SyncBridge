"""AE panel client (sbclient.js) in Node against the real server, with a SyncClient as Maya.

Needs node (with the built-in WebSocket, Node 22+) and the server packages.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest

from syncbridge.client.sync_client import SyncClient
from syncbridge.core import envelope

from .test_server import HAVE_SERVER, TOKEN, ServerFixture, _maya_after, ae_export, maya_export

DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cep_driver.js")
MAYA_SETTINGS = {"fps": [24, 1], "time_unit": "film", "playback_range": [11, 34], "animation_range": [1, 120],
                 "pixel_aspect": 1.0, "resolution": [1920, 1080], "current_frame": 1.0}


def _node_ok():
    node = shutil.which("node")
    if not node:
        return False
    out = subprocess.run([node, "-e", "process.stdout.write(typeof WebSocket)"],
                         capture_output=True, encoding="utf-8", timeout=30)
    return out.stdout == "function"


@unittest.skipUnless(HAVE_SERVER and _node_ok(), "needs the server packages and Node 22+ (WebSocket)")
class CepClientTest(ServerFixture):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.export_path = os.path.join(self.tmp, "ae_export.json")
        envelope.save(self.export_path, ae_export())
        self.applied = []
        self.maya = SyncClient("maya", {
            "export.request": lambda msg: {"export": maya_export()},
            "apply.request": self._maya_apply,
            "guide.apply.request": self._maya_guide,
            "markers.apply.request": self._maya_markers,
            "settings.export.request": lambda msg: {"settings": dict(MAYA_SETTINGS)},
            "settings.apply.request": self._maya_settings,
            "pixelmap.apply.request": self._maya_pixelmap,
        }, notices={"time.set": lambda msg: self.times.append(msg["data"]["t"]),
                    "time.sync.state": lambda msg: self.states.append(msg["data"]),
                    "timing.state": lambda msg: self.origins.append(msg["data"])})
        self.origins = []
        self.settings_plans = []
        self.pixelmaps = []
        self.times = []
        self.states = []
        self.markers = []
        self.guides = []
        self.maya.connect(port=self.port, token=TOKEN)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)
            for stream in (p.stdin, p.stdout):
                if stream:
                    stream.close()
        self.maya.disconnect()
        shutil.rmtree(self.tmp)
        super().tearDown()

    def _maya_apply(self, msg):
        env = msg["data"]["apply"]
        self.applied.append(env)
        return {"status": "applied", "after": _maya_after(env["data"]["native"])}

    def _maya_guide(self, msg):
        guide = msg["data"]["guide"]
        self.guides.append(guide)
        return {"status": "applied", "camera": "persp", "render": [2112, 1188],
                "comp": [guide["width"], guide["height"]], "warnings": []}

    def _maya_markers(self, msg):
        self.markers.append(msg["data"])
        return {"status": "applied", "count": len(msg["data"]["export"]["data"]["keys"]),
                "first": "1001", "last": "1097", "bookmarks": 4}

    def _maya_pixelmap(self, msg):
        self.pixelmaps.append(msg["data"])
        return {"status": "applied", "created": True, "mapping": {"id": "vl-1", "name": "BG", "text": "BG: AE Comp 1 / BG"},
                "values": {"hfo": -0.09}, "shift_px": [123.25, -47.5], "max_error_px": 0.0, "warnings": []}

    def _maya_settings(self, msg):
        plan = msg["data"]["plan"]
        self.settings_plans.append(msg["data"])
        return {"status": "applied", "after": dict(MAYA_SETTINGS, **{k: v for k, v in plan["apply"].items()
                                                                     if k in MAYA_SETTINGS},
                                                  fps=[24, 1])}

    def driver(self, *args, export=None):
        p = subprocess.Popen(["node", DRIVER, str(self.port), TOKEN, export or self.export_path] + list(args),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             encoding="utf-8")
        self.procs.append(p)
        events = []
        threading.Thread(target=lambda: [events.append(json.loads(line)) for line in p.stdout
                                         if line.startswith("{")], daemon=True).start()
        return p, events

    def wait(self, predicate, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        return False

    def test_panel_receives_maya_to_ae(self):
        p, events = self.driver("serve")
        self.assertTrue(self.wait(lambda: any(e["event"] == "peers" and "ae" in e["peers"] for e in events)))
        self.assertTrue(self.wait(lambda: any(x["app"] == "ae" for x in self.maya.peers)))
        results = []
        self.maya.request_transfer("maya2ae", {"origin": 1}, results.append)
        self.assertTrue(self.wait(lambda: results))
        self.assertEqual(results[0]["kind"], "transfer.result", results[0])
        self.assertEqual(results[0]["data"]["status"], "applied")
        apply_events = [e for e in events if e["event"] == "apply"]
        self.assertEqual(len(apply_events), 1)
        self.assertEqual(apply_events[0]["kind"], "ae.timeremap.apply")
        self.assertEqual(apply_events[0]["origin"], "Maya")
        self.assertNotIn("readback", results[0]["data"])   # the fake host sends no `after`

    def test_panel_requests_ae_to_maya(self):
        p, events = self.driver("request", "ae2maya")
        self.assertEqual(p.wait(30), 0, events)
        result = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(result["kind"], "transfer.result", result)
        self.assertEqual(result["data"]["status"], "applied")
        self.assertTrue(result["data"]["readback"]["passed"])
        self.assertEqual(len(self.applied), 1)

    def test_panel_sends_the_comp_guide(self):
        # D-16: "解像度の枠" -> guide.request -> Maya draws the frame.
        p, events = self.driver("guide")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "guide.result", reply)
        self.assertEqual((reply["data"]["status"], reply["data"]["camera"]), ("applied", "persp"))
        self.assertEqual(reply["data"]["target"]["client_id"], self.maya.client_id)
        self.assertEqual(self.guides, [{"name": "Comp 1", "width": 1920, "height": 1080, "pixelAspect": 1.0}])

    def test_comp_guide_without_a_comp(self):
        p, events = self.driver("guide", export="ERROR")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "error")
        self.assertIn("コンポジションを開いてください", reply["data"]["message"])
        self.assertEqual(self.guides, [])

    def test_panel_sends_key_markers(self):
        # D-18: "リマップのキー位置" -> the selected layer's export + the origin frame.
        p, events = self.driver("markers")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "markers.result", reply)
        self.assertEqual(reply["data"]["count"], 4)
        self.assertEqual(self.markers[0]["options"], {"origin": 1001})
        self.assertEqual(self.markers[0]["export"]["kind"], "ae.timeremap.export")

    def test_key_markers_without_a_layer(self):
        p, events = self.driver("markers", export="ERROR")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "error")
        self.assertIn(u"レイヤーを 1 つだけ選択", reply["data"]["message"])
        self.assertEqual(self.markers, [])

    def test_host_error_reaches_maya(self):
        p, events = self.driver("serve", export="ERROR")
        self.assertTrue(self.wait(lambda: any(x["app"] == "ae" for x in self.maya.peers)))
        results = []
        self.maya.request_transfer("maya2ae", {"origin": 1}, results.append)
        self.assertTrue(self.wait(lambda: results))
        self.assertEqual(results[0]["kind"], "error")
        # Localized by the panel, prefixed with the app name by the server.
        self.assertEqual(results[0]["data"]["message"],
                         "After Effects: コンポ「Comp 1」でレイヤーを 1 つだけ選択してから、もう一度送ってください（現在 0 個選択中）。")
        logs = [e["text"] for e in events if e["event"] == "log"]
        self.assertTrue(any("レイヤーを 1 つだけ選択" in t for t in logs), logs)

    def test_panel_receives_scene_settings_from_maya(self):
        # D-21: Maya's settings change the comp after the confirmation in AE.
        p, events = self.driver("serve")
        self.assertTrue(self.wait(lambda: any(x["app"] == "ae" for x in self.maya.peers)))
        results = []
        self.maya.request("settings.request", {"direction": "maya2ae", "options": {"origin": 1}}, results.append)
        self.assertTrue(self.wait(lambda: results))
        data = results[0]["data"]
        self.assertEqual(data["status"], "applied", results[0])
        self.assertTrue(data["readback"]["passed"])
        applied = [e for e in events if e["event"] == "applySettings"][0]
        self.assertAlmostEqual(applied["apply"]["duration"], 5.0)
        self.assertAlmostEqual(applied["apply"]["displayStartTime"], 1 / 24.0)
        self.assertIn(u"アニメーション範囲: 0〜95 → 1〜120", applied["message"])   # Japanese survives jsxCall

    def test_panel_answers_the_layer_list(self):
        # D-28: Maya's node editor asks for the active comp's layers.
        p, events = self.driver("serve")
        self.assertTrue(self.wait(lambda: any(x["app"] == "ae" for x in self.maya.peers)))
        results = []
        self.maya.request("layers.request", {}, results.append)
        self.assertTrue(self.wait(lambda: results))
        self.assertEqual(results[0]["kind"], "layers.result", results[0])
        self.assertEqual([(x["name"], x["kind"]) for x in results[0]["data"]["layers"]],
                         [("BG", "still"), ("CHAR_A", "sequence")])
        self.assertEqual(results[0]["data"]["comp"]["name"], "Comp 1")

    def test_panel_answers_the_layer_motion(self):
        # Phase 3 (D-30): Maya asks for one layer's transform at many times; the query reaches the JSX.
        p, events = self.driver("serve")
        self.assertTrue(self.wait(lambda: any(x["app"] == "ae" for x in self.maya.peers)))
        results = []
        self.maya.request("motion.request", {"comp_id": 12, "comp": "Comp 1", "layer_id": 345, "layer": "BG",
                                             "times": [0, 0.5]}, results.append)
        self.assertTrue(self.wait(lambda: results))
        self.assertEqual(results[0]["kind"], "motion.result", results[0])
        self.assertEqual([s["position"][0] for s in results[0]["data"]["samples"]], [960, 1010])
        self.assertEqual(results[0]["data"]["layer"]["id"], 345)

    def test_panel_answers_the_time_remaps(self):
        # D-57: Maya reads the linked layers; one that is gone is told in Japanese on its own row
        p, events = self.driver("serve")
        self.assertTrue(self.wait(lambda: any(x["app"] == "ae" for x in self.maya.peers)))
        results = []
        self.maya.request("remaps.request", {"list": True, "layers": [
            {"comp_id": 12, "comp": "Comp 1", "layer_id": 346, "layer": u"キャラA"},
            {"comp_id": 12, "comp": "Comp 1", "layer_id": 9, "layer": "gone"}]}, results.append)
        self.assertTrue(self.wait(lambda: results))
        self.assertEqual(results[0]["kind"], "remaps.result", results[0])
        good, gone = results[0]["data"]["remaps"]
        self.assertEqual((good["layer"], good["values"], good["keys"]), (u"キャラA", [0, 0], [0, 0.5]))
        self.assertEqual(gone["message"], u"コンポ「Comp 1」にレイヤー「gone」がありません。")
        self.assertEqual(results[0]["data"]["candidates"][0]["layer"], u"キャラA")

    def test_one_origin_frame(self):
        # D-38: Maya's scene value reaches the panel's field, the panel's change reaches Maya
        self.maya.send("timing.set", {"origin": 1001})
        p, events = self.driver("origin")
        self.assertTrue(self.wait(lambda: any(e["event"] == "origin" and e["origin"] == 1001 for e in events)), events)
        self.assertTrue(self.wait(lambda: any(o["origin"] == 1009 for o in self.origins)), self.origins)

    def test_panel_answers_with_its_time_to_align_the_origin(self):
        # D-50: the panel's button and Maya's request both send the active comp's time; Maya's result is reported
        aligns = []
        self.maya.notices["timing.align"] = lambda msg: aligns.append(msg["data"])
        p, events = self.driver("align")
        self.assertTrue(self.wait(lambda: aligns), events)                  # the panel's button
        self.assertEqual(aligns[0]["comp"], "Comp 1", aligns)
        self.maya.send("timing.align.request", {})
        self.assertTrue(self.wait(lambda: len(aligns) == 2), aligns)        # Maya's button
        self.assertEqual(aligns[1], aligns[0])
        result = {"frame": 1010.0, "t": aligns[0]["t"], "comp": "Comp 1", "origin": 926.0, "before": 1001.0}
        self.maya.send("timing.aligned", result)
        self.assertTrue(self.wait(lambda: any(e["event"] == "aligned" and e["data"] == result for e in events)), events)

    def test_panel_requests_scene_settings_to_maya(self):
        p, events = self.driver("settings", "ae2maya")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "settings.result", reply)
        self.assertEqual(reply["data"]["status"], "applied")
        self.assertEqual(self.settings_plans[0]["plan"]["apply"]["animation_range"], [1.0, 96.0])

    def test_panel_sends_the_bg_position(self):
        # D-24: "レイヤーの初期位置を Maya へ" -> the selected layer's transform -> Maya
        p, events = self.driver("pixelmap")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "pixelmap.result", reply)
        self.assertEqual(reply["data"]["status"], "applied")
        self.assertEqual(self.pixelmaps[0]["info"]["layer"]["position"], [1083.25, 492.5])

    def test_bg_position_from_a_layer_without_an_image(self):
        p, events = self.driver("pixelmap", export="ERROR")
        self.assertEqual(p.wait(30), 0, events)
        reply = [e for e in events if e["event"] == "result"][0]["reply"]
        self.assertEqual(reply["kind"], "error")
        self.assertIn(u"画像がありません", reply["data"]["message"])
        self.assertEqual(self.pixelmaps, [])

    def test_time_slider_sync_with_maya(self):
        # D-22: AE switches it on and leads; a scrub in AE reaches Maya; Maya's time moves AE
        # and is not sent back.
        p, events = self.driver("timesync")
        self.assertTrue(self.wait(lambda: any(s["enabled"] for s in self.states)))
        self.assertTrue(self.wait(lambda: 0.0 in self.times), self.times)       # AE's time when switched on
        self.assertTrue(self.wait(lambda: 2.0 in self.times), (self.times, events))   # the scrub
        self.maya.send("time.update", {"t": 1.5})
        self.assertTrue(self.wait(lambda: any(e["event"] == "setTime" and e["t"] == 1.5 for e in events)))
        time.sleep(0.6)                                                       # a few polls later
        self.assertNotIn(1.5, self.times)
        self.maya.send("time.sync", {"enabled": False})
        self.assertTrue(self.wait(lambda: not self.states[-1]["enabled"]))

    def test_time_reads_pause_while_maya_leads(self):
        # 2026-10-23: reads every 0.05 s, but none for 0.3 s after Maya moved AE (they would queue
        # in front of setTime in AE's one-at-a-time evalScript).
        script = (
            "const C = require(%r);"
            "let now = 1000, tick = null; const calls = [];"
            "const host = {call(name, args, cb) { calls.push(name); cb(name === 'setTime' ? {time: Number(args[0])}"
            "  : {time: 0, frameDuration: 1 / 24}); }};"
            "const c = new C({host, WebSocketImpl: null, now: () => now,"
            "  setInterval: (fn, ms) => { tick = fn; return 1; }, clearInterval: () => {}});"
            "c._send = () => {};"
            "c._setTimeState({enabled: true, follow_playback: false, by: 'maya-1'});"
            "tick(); const first = calls.filter(n => n === 'compTime').length;"
            "c._applyTime(1.0); now += 100; tick();"
            "const during = calls.filter(n => n === 'compTime').length;"
            "now += C.QUIET_AFTER_SET_MS; tick();"
            "const after = calls.filter(n => n === 'compTime').length;"
            "const logs = []; c.onLog = (t) => logs.push(t);"
            "c._setTimeState({enabled: false, follow_playback: false, by: 'maya-1'});"
            "process.stdout.write(JSON.stringify([C.TIME_POLL_MS, first, during, after, logs]));"
            % os.path.join(os.path.dirname(DRIVER), "..", "..", "after_effects", "panel", "js", "sbclient.js"))
        out = subprocess.run(["node", "-e", script], capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        result = json.loads(out.stdout)
        self.assertEqual(result[:4], [50, 1, 1, 2])
        # switching off reports the measured delays (the fake host answers at once: 0 ms)
        self.assertEqual(len(result[4]), 1)
        self.assertIn(u"同期の計測（AE）: AE で時間を設定 平均 0 ms（最大 0、1 回）", result[4][0])
        self.assertIn(u"読みに行った間隔 平均 400 ms", result[4][0])

    def test_user_message_fallbacks(self):
        script = (
            "const C = require(%r);"
            "const out = ["
            "  C.userMessage({error: 'x', user: true, code: 'remap_off', params: {layer: 'L'}}),"
            "  C.userMessage({error: 'Plain English', user: true, code: 'unknown_code'}),"
            "  C.userMessage({error: 'boom', user: false}),"
            "  C.userMessage({error: 'srv', user: true, code: 'no_server'})"
            "];"
            "process.stdout.write(JSON.stringify(out));"
            % os.path.join(os.path.dirname(DRIVER), "..", "..", "after_effects", "panel", "js", "sbclient.js"))
        out = subprocess.run(["node", "-e", script], capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        messages = json.loads(out.stdout)
        self.assertEqual(messages[0], "レイヤー「L」のタイムリマップが有効になっていません。")
        self.assertEqual(messages[1], "Plain English")
        self.assertEqual(messages[2], "ExtendScript error: boom")
        self.assertIn("Connect", messages[3])

    def test_wrong_token_is_reported(self):
        p = subprocess.Popen(["node", DRIVER, str(self.port), "wrong", self.export_path, "request", "ae2maya"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             encoding="utf-8")
        self.procs.append(p)
        out, _ = p.communicate(timeout=40)
        self.assertIn("invalid session token", out)


if __name__ == "__main__":
    unittest.main()
