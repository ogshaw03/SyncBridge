"""Maya's connection to the SyncBridge Local Sync Server (Phase 1-B).

One SyncClient per Maya session. Server requests are answered on Maya's main
thread through maya.utils.executeDeferred (H-MY-14):

    export.request -> exchange.build_export(allow_missing=True)
    apply.request  -> exchange.apply_envelope(...)   (confirmation dialog, backup, undo, readback)
    guide.apply.request -> comp_guide.show(...)      (AE comp frame in the active view, D-16)
    markers.apply.request -> key_markers.apply(...)  (AE key timings as markers, D-18)
    settings.export.request / settings.apply.request -> scene_settings (FPS, ranges, D-21)
    time.sync.state / time.set -> time_sync (time slider sync, D-22)
    pixelmap.apply.request -> pixel_mapping.apply_from_ae (AE BG position on the mapped camera, D-24)
    live.sync.state / live.changed -> live_sync (AE layers to the dedicated cameras while it is on, D-41)

    import syncbridge_maya.service as svc
    svc.connect(start_server=True)
    svc.send_to_ae({"origin": 1})        # result is printed and passed to listeners
"""
from __future__ import annotations

from typing import Callable, List, Optional

import maya.utils
from maya import cmds

from syncbridge import protocol
from syncbridge.client import launcher
from syncbridge.client.sync_client import ConnectError, SyncClient
from syncbridge.core import time_sync as core_time_sync

from . import comp_guide, exchange, key_markers, scene_settings
from .time_sync import MayaTimeSync

_client: Optional[SyncClient] = None
_listeners: List[Callable[[str, object], None]] = []
_time_state = {"enabled": False, "follow_playback": False, "by": None}


def _send_time(t: float) -> bool:
    # sent_at: the receiving app measures the delay (same PC, same clock)
    return _client is not None and _client.send("time.update", {"t": t, "sent_at": core_time_sync.now_ms()})


_timesync = MayaTimeSync(_send_time)

# The live client is also remembered in __main__, which survives reloading these
# modules. Reloading (e.g. deleting syncbridge* from sys.modules and importing again)
# used to leave the old connection open and still receiving transfers (V-P1C).
_REGISTRY_KEY = "_syncbridge_maya_client"


def _registered() -> Optional[SyncClient]:
    import __main__
    return getattr(__main__, _REGISTRY_KEY, None)


def _register(client_obj: Optional[SyncClient]) -> None:
    import __main__
    setattr(__main__, _REGISTRY_KEY, client_obj)


def _close_previous() -> None:
    """Disconnect a client left over from an earlier load of this module."""
    old = _registered()
    if old is not None and old is not _client:
        try:
            if old.connected:
                print("SyncBridge: closing the connection of a previous load (%s)" % old.client_id)
                old.disconnect()
        finally:
            _register(None)


def add_listener(fn: Callable[[str, object], None]) -> None:
    """fn(event, payload) on the main thread: client events and "transfer_result"."""
    if fn not in _listeners:
        _listeners.append(fn)


def remove_listener(fn) -> None:
    if fn in _listeners:
        _listeners.remove(fn)


def _notify(event: str, payload) -> None:
    for fn in list(_listeners):
        try:
            fn(event, payload)
        except Exception as exc:  # a broken UI must not break the client
            print("SyncBridge: listener error: %s" % exc)


def announce(event: str, payload=None) -> None:
    """Tell the listeners about something done in Maya's own windows (e.g. "layer_map")."""
    _notify(event, payload)
    if event == "layer_map":
        from . import live_sync
        live_sync.publish_watch()          # the links changed: the AE layers to watch may too (D-41)


def _on_event(event: str, payload) -> None:
    if event == "connected":
        print("SyncBridge: connected as %s" % payload.get("client_id"))
    elif event == "disconnected":
        print("SyncBridge: disconnected (%s)" % payload)
        _timesync.stop()
        _time_state.update(enabled=False, by=None)
        _notify("time_sync", dict(_time_state))
        from . import live_sync
        live_sync.on_state({"data": {"enabled": False, "layers": []}})
    elif event == "error":
        cmds.warning("SyncBridge: %s" % payload.get("message"))
    _notify(event, payload)


def _handle_export(msg: dict) -> dict:
    return {"export": exchange.build_export(allow_missing=True)}


def _handle_apply(msg: dict) -> dict:
    """Apply what the server sends (AE -> Maya), then tell the listeners how it went.

    The requester (AE) gets the transfer.result; Maya's own panel only sees
    this request, so the outcome is reported here ("applied" event).
    """
    apply_env = msg["data"]["apply"]
    try:
        result = exchange.apply_envelope(apply_env, confirm=True, origin="After Effects")
    except Exception as exc:
        _notify("applied", {"status": "failed", "message": str(exc)})
        raise
    _notify("applied", {"status": result["status"], "keys": len(apply_env["data"]["native"]["keys"]),
                        "readback": result.get("app_readback"), "backup": result.get("backup")})
    return result


def _handle_guide(msg: dict) -> dict:
    """Show the AE comp's frame in the active view; the panel hears about it ("guide" event)."""
    guide = dict(msg["data"]["guide"])
    guide["name"] = ("AE %s" % guide.get("name", "")).strip()     # the label says it came from AE
    try:
        result = comp_guide.show(guide)
    except Exception as exc:
        _notify("guide", {"status": "failed", "message": str(exc)})
        raise
    _notify("guide", dict(result, name=msg["data"]["guide"].get("name")))
    return result


def _handle_markers(msg: dict) -> dict:
    """Store AE's Time Remap key timings as markers; the panel hears about it ("markers" event)."""
    try:
        result = key_markers.apply(msg["data"]["export"], msg["data"].get("options"))
    except Exception as exc:
        _notify("markers", {"status": "failed", "message": str(exc)})
        raise
    _notify("markers", result)
    return result


def _handle_pixelmap(msg: dict) -> dict:
    """The AE BG layer's position on the mapped camera (D-24); the panel hears about it ("pixelmap")."""
    from . import pixel_mapping
    try:
        result = pixel_mapping.apply_from_ae(msg["data"]["info"], msg["data"].get("options"))
    except Exception as exc:
        _notify("pixelmap", {"status": "failed", "message": str(exc)})
        raise
    _notify("pixelmap", result)
    return result


def _handle_settings_export(msg: dict) -> dict:
    return {"settings": scene_settings.read()}


def _handle_settings_apply(msg: dict) -> dict:
    """Change the scene settings as the hub planned (after the user confirms); the panel hears about it."""
    data = msg["data"]
    try:
        result = scene_settings.apply(data["plan"], data.get("message") or "")
    except Exception as exc:
        _notify("settings_applied", {"status": "failed", "message": str(exc)})
        raise
    _notify("settings_applied", dict(result, changes=data["plan"].get("changes", [])))
    return result


def _on_time_state(msg: dict) -> None:
    data = msg["data"]
    _time_state.update(enabled=bool(data["enabled"]), follow_playback=bool(data.get("follow_playback")),
                       by=data.get("by"))
    _timesync.set_state(_time_state["enabled"], _time_state["follow_playback"])
    _notify("time_sync", dict(_time_state))
    if not _time_state["enabled"] and _timesync.last_summary:
        _notify("time_sync_stats", _timesync.last_summary)
        _timesync.last_summary = ""


def _on_time_set(msg: dict) -> None:
    _timesync.apply_time(float(msg["data"]["t"]), msg["data"].get("sent_at"))


# -- one Origin frame (D-38): the scene holds it, the hub hands it to every panel ---------------------
_scene_jobs: List[int] = []


def _publish_origin() -> None:
    """The scene's Origin frame to the hub (on connect and when a scene is opened)."""
    from . import live_sync, timing
    value = timing.origin()
    _timesync.origin = value
    if is_connected():
        _client.send("timing.set", {"origin": value})
    _notify("timing", value)
    live_sync.reset()                      # another scene: its links and cameras (D-41)
    live_sync.publish_watch(force=True)


def _on_timing(msg: dict) -> None:
    """Another panel (AE) changed the Origin frame: keep it in the scene."""
    from . import timing
    data = msg["data"]
    if _client is not None and data.get("by") == _client.client_id:
        return
    value = float(data["origin"])
    timing.set_origin(value)
    _timesync.origin = value
    _notify("timing", value)


def _on_time_align(msg: dict) -> None:
    """AE's current comp time arrived (D-50): the Origin frame that makes it Maya's current frame."""
    from . import timing
    from .time_sync import _fps
    data = msg["data"]
    if data["t"] is None:
        _notify("origin_aligned", {"status": "no_comp"})
        return
    t, before, frame = float(data["t"]), timing.origin(), cmds.currentTime(q=True)
    origin = core_time_sync.origin_for(frame, t, _fps())
    result = {"frame": frame, "t": t, "comp": data.get("comp"), "origin": origin, "before": before}
    if is_connected():
        _client.send("timing.aligned", result)     # before timing.set: the AE panel reports this one
    set_time_origin(origin)
    _notify("origin_aligned", dict(result, status="aligned"))
    _notify("timing", origin)


def align_origin() -> None:
    """The Origin frame from where both time sliders are now (D-50): ask AE for its time."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")
    _client.send("timing.align.request", {})


def _watch_scenes() -> None:
    for job in _scene_jobs:
        if job is not None and cmds.scriptJob(exists=job):
            cmds.scriptJob(kill=job, force=True)
    del _scene_jobs[:]
    for event in ("SceneOpened", "NewSceneOpened"):
        _scene_jobs.append(cmds.scriptJob(event=[event, _publish_origin]))      # None in mayapy


def _on_live_state(msg: dict) -> None:
    from . import live_sync
    live_sync.on_state(msg)


def _on_live_changed(msg: dict) -> None:
    from . import live_sync
    live_sync.on_changed(msg)


def live_sync_state() -> dict:
    from . import live_sync
    return dict(live_sync.state)


def set_live_sync(enabled: bool) -> None:
    """Switch the shared live sync of AE layers to Maya (D-41)."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")
    _client.send("live.sync", {"enabled": bool(enabled)})


def client() -> Optional[SyncClient]:
    return _client


def is_connected() -> bool:
    return _client is not None and _client.connected


def connect(start_server: bool = True, port: Optional[int] = None) -> dict:
    """Connect to the server (starting it first if asked). Returns the welcome data."""
    global _client
    if is_connected():
        return {"client_id": _client.client_id}
    _close_previous()
    info = {}
    if start_server:
        # The hub may run on another port when 8765 is taken; the result says which.
        info = launcher.ensure_server(port or protocol.DEFAULT_PORT)
        if info.get("note"):
            print("SyncBridge: %s" % info["note"])
        port = port or info.get("port")
    _client = SyncClient(
        "maya",
        handlers={"export.request": _handle_export, "apply.request": _handle_apply,
                  "guide.apply.request": _handle_guide, "markers.apply.request": _handle_markers,
                  "settings.export.request": _handle_settings_export,
                  "settings.apply.request": _handle_settings_apply,
                  "pixelmap.apply.request": _handle_pixelmap},
        notices={"time.sync.state": _on_time_state, "time.set": _on_time_set, "timing.state": _on_timing,
                 "timing.align": _on_time_align, "live.sync.state": _on_live_state, "live.changed": _on_live_changed},
        dispatch=maya.utils.executeDeferred,
        on_event=_on_event,
        version=cmds.about(version=True),
        document=lambda: cmds.file(q=True, sn=True) or "untitled",
    )
    welcome = _client.connect(port=port)
    _register(_client)
    _watch_scenes()
    _publish_origin()
    if info.get("note"):
        welcome = dict(welcome, note=info["note"])
    return welcome


def disconnect() -> None:
    if _client is not None:
        _client.disconnect()
    if _registered() is _client:
        _register(None)
    for job in _scene_jobs:
        if job is not None and cmds.scriptJob(exists=job):
            cmds.scriptJob(kill=job, force=True)
    del _scene_jobs[:]


def shutdown() -> None:
    """Before a new version's modules replace these (hot_reload, D-56): leave no connection, callback or
    listener of this load behind."""
    disconnect()
    _timesync.stop()
    _time_state.update(enabled=False, follow_playback=False, by=None)
    del _listeners[:]


def peers() -> list:
    return list(_client.peers) if _client is not None else []


def _transfer(direction: str, options: Optional[dict], callback=None) -> str:
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")

    def done(reply: dict) -> None:
        if reply["kind"] == "error":
            cmds.warning("SyncBridge: %s failed: %s" % (direction, reply["data"].get("message")))
        else:
            data = reply["data"]
            print("SyncBridge: %s" % protocol.describe_result(data))
            if data.get("message"):
                print("SyncBridge: %s" % data["message"])
            for w in (data.get("report") or {}).get("warnings", []):
                cmds.warning("SyncBridge: " + w)
        _notify("transfer_result", reply)
        if callback:
            callback(reply)

    return _client.request_transfer(direction, options, done)


def send_to_ae(options: Optional[dict] = None, callback=None) -> str:
    """Maya -> AE: the selected layer in the active AE comp receives the Time Remap."""
    return _transfer("maya2ae", options, callback)


def receive_from_ae(options: Optional[dict] = None, callback=None) -> str:
    """AE -> Maya: the selected AE layer's Time Remap replaces the Scene Time Warp."""
    return _transfer("ae2maya", options, callback)


def send_settings(direction: str, items: List[str], origin: float, callback=None) -> str:
    """Scene settings Maya -> AE ("maya2ae") or AE -> Maya ("ae2maya"); the target app confirms."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")

    def done(reply: dict) -> None:
        if reply["kind"] == "error":
            cmds.warning("SyncBridge: settings %s failed: %s" % (direction, reply["data"].get("message")))
        else:
            print("SyncBridge: settings %s %s" % (direction, reply["data"].get("status")))
        _notify("settings_result", reply)
        if callback:
            callback(reply)

    return _client.request("settings.request", {"direction": direction, "items": list(items),
                                                "options": {"origin": origin}}, done)


def request_ae_layers(callback, main: Optional[dict] = None) -> str:
    """AE layers for the layer map (D-28): the active comp's, or with main = {id, name} that comp's
    (D-40: a precomp inside it may be open in AE). callback(reply) gets layers.result {comp, active,
    layers} or an error, on Maya's main thread."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")
    data = {"main_comp_id": main.get("id"), "main_comp": main.get("name")} if main else {}
    return _client.request("layers.request", data, callback)


def request_ae_motion(query: dict, callback) -> str:
    """One AE layer's transform at many comp times (Phase 3, D-30): query = {comp_id, comp, layer_id,
    layer, times}; callback(reply) gets motion.result {comp, layer, samples} or an error."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")
    return _client.request("motion.request", query, callback)


def request_ae_remaps(query: dict, callback) -> str:
    """The Time Remap of AE layers for the characters' timing (D-57): query = {list, prints, focus, layers};
    callback(reply) gets remaps.result {remaps, [comp, candidates, others]} or an error."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")
    return _client.request("remaps.request", query, callback)


def time_sync_origin() -> float:
    """The tool's Origin frame (Maya frame of AE comp time 0), the scene's (D-38)."""
    from . import timing
    return timing.origin()


def time_sync_state() -> dict:
    return dict(_time_state)


def set_time_origin(origin: float) -> None:
    """Change the tool's Origin frame (the panel's field): kept in the scene, handed to the AE panel."""
    from . import timing
    _timesync.origin = float(origin)
    if timing.set_origin(origin) and is_connected():
        _client.send("timing.set", {"origin": float(origin)})


def set_time_sync(enabled: bool, follow_playback: bool = False, lead: bool = True) -> None:
    """Switch the shared time slider sync; when switching it on, Maya's time leads (lead=True)."""
    if not is_connected():
        raise ConnectError("not connected to the SyncBridge server")
    _client.send("time.sync", {"enabled": bool(enabled), "follow_playback": bool(follow_playback)})
    if enabled and lead:
        _timesync.push_current()


# A reload of this module must not leave the previous connection behind.
_close_previous()
