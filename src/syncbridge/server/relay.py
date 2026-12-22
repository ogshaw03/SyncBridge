"""Requests from AE that the hub validates and relays to Maya (D-16, D-18).

    requester (AE) --<name>.request--> hub
    hub --<name>.apply.request--> Maya    (Maya does the work with syncbridge.core)
    hub --<name>.result--> requester

    guide    the comp frame shown in the Maya view (core.comp_guide; display only)
    markers  the Time Remap key timings as Maya markers (core.markers; saved in the scene)
    pixelmap the AE BG layer's position on the mapped Maya camera (core.pixel_mapping, D-24)

Recorded in the transfer history with the data type of the flow.
"""
from __future__ import annotations

from .. import protocol
from ..core import comp_guide, envelope
from .connections import Client, ConnectionManager, RequestFailed

RELAY_TIMEOUT = 30.0
NO_MAYA = u"Maya が接続されていません。Maya の SyncBridge パネルで Connect を押してください。"


class RelayToMaya:
    """Base: validate a request from AE, ask Maya, answer the requester (never raises)."""
    DATA_TYPE = ""
    MAYA_KIND = ""
    TARGET_APP = "maya"
    DIRECTION = "ae2maya"
    NO_TARGET = NO_MAYA
    RECORD = True            # in the transfer history

    def __init__(self, manager: ConnectionManager, timeout: float = RELAY_TIMEOUT, history=None):
        self.manager = manager
        self.timeout = timeout
        self.history = history

    def payload(self, data: dict) -> dict:
        """The data for Maya; raises RequestFailed for a bad request."""
        raise NotImplementedError

    def finish(self, result: dict) -> dict:
        return result

    async def handle(self, requester: Client, request: dict) -> None:
        item = None
        if self.history is not None and self.RECORD:
            item = self.history.start(requester.client_id, {"data": {"direction": self.DIRECTION,
                                                                     "data_type": self.DATA_TYPE}})
        try:
            result = await self._run(requester, request)
        except RequestFailed as exc:
            await self._fail(item, requester, request, exc.code, exc.message)
            return
        except Exception as exc:  # report, never kill the connection loop
            await self._fail(item, requester, request, protocol.E_APP, "%s: %s" % (type(exc).__name__, exc))
            return
        if item is not None:
            self.history.finish(item, result=result)
        await self.manager.send(requester, protocol.reply(request, result))

    async def _run(self, requester: Client, request: dict) -> dict:
        data = request["data"]
        payload = self.payload(data)
        try:
            target = self.manager.pick(self.TARGET_APP, data.get("target"))
        except RequestFailed as exc:
            raise RequestFailed(exc.code, self.NO_TARGET)
        reply = await self.manager.request(target, self.MAYA_KIND, payload, self.timeout)
        result = dict(reply["data"])
        result.update(source=requester.summary(), target=target.summary())
        return self.finish(result)

    async def _fail(self, item, requester: Client, request: dict, code: str, message: str) -> None:
        if item is not None:
            self.history.finish(item, error_code=code, message=message)
        try:
            await self.manager.send(requester, protocol.error(code, message, reply_to=request["event_id"]))
        except Exception:
            pass


class GuideFlow(RelayToMaya):
    """guide.request {comp: {name, width, height, pixelAspect}} (D-16)."""
    DATA_TYPE = "comp_guide"
    MAYA_KIND = "guide.apply.request"

    def payload(self, data: dict) -> dict:
        try:
            comp = comp_guide.parse_comp(data["comp"])
        except ValueError as exc:
            raise RequestFailed(protocol.E_BAD_MESSAGE, "comp: %s" % exc)
        return {"guide": {"name": comp["name"], "width": comp["width"], "height": comp["height"],
                          "pixelAspect": comp["pixel_aspect"]}}

    def finish(self, result: dict) -> dict:
        if result.get("warnings") and not result.get("message"):
            result["message"] = " / ".join(result["warnings"])
        return result


class MarkerFlow(RelayToMaya):
    """markers.request {export: ae.timeremap.export envelope, options: {origin, ...}} (D-18).

    Maya converts the key times with its own frame rate (core.markers), stores the markers in
    the scene and makes the time slider bookmarks and the viewport overlay.
    """
    DATA_TYPE = "key_markers"
    MAYA_KIND = "markers.apply.request"

    def payload(self, data: dict) -> dict:
        export = data["export"]
        try:
            envelope.check(export, "ae.timeremap.export")
        except ValueError as exc:
            raise RequestFailed(protocol.E_BAD_MESSAGE, "export: %s" % exc)
        if not export["data"].get("keys"):
            layer = (export["data"].get("layer") or {}).get("name", "")
            raise RequestFailed(protocol.E_CONVERSION,
                                u"レイヤー「%s」のタイムリマップにキーがありません。何も送っていません。" % layer)
        options = data.get("options") or {}
        if not isinstance(options, dict):
            raise RequestFailed(protocol.E_BAD_MESSAGE, "options must be an object")
        return {"export": export, "options": options}


NO_AE = u"After Effects が接続されていません。After Effects の SyncBridge パネルで Connect を押してください。"


class LayersFlow(RelayToMaya):
    """layers.request {[main_comp_id, main_comp]} from Maya (the layer map, D-28): AE answers the layers of
    the main comp (else the active comp), each with `selected` in the comp open in AE (D-40), and `active`.

        maya --layers.request--> hub --layers.export.request--> AE --layers.export.result--> hub
        hub --layers.result {comp, layers, source, target}--> maya
    Not recorded in the transfer history (it only reads)."""
    DATA_TYPE = "ae_layers"
    MAYA_KIND = "layers.export.request"
    TARGET_APP = "ae"
    DIRECTION = "maya2ae"
    NO_TARGET = NO_AE
    RECORD = False

    def payload(self, data: dict) -> dict:
        # the layer map's main comp (D-40): listed even while a precomp inside it is open in AE
        if data.get("main_comp_id") is None and not data.get("main_comp"):
            return {}
        return {"main_comp_id": data.get("main_comp_id"), "main_comp": data.get("main_comp")}


class MotionFlow(LayersFlow):
    """motion.request {comp_id, comp, layer_id, layer, times: [AE comp seconds]} from Maya (Phase 3, D-30):
    AE answers the layer's transform at each time; Maya keys the linked camera with it."""
    DATA_TYPE = "ae_motion"
    MAYA_KIND = "motion.export.request"

    def payload(self, data: dict) -> dict:
        try:
            times = [float(t) for t in data["times"]]
        except (KeyError, TypeError, ValueError) as exc:
            raise RequestFailed(protocol.E_BAD_MESSAGE, "times: %s" % exc)
        if not times:
            raise RequestFailed(protocol.E_BAD_MESSAGE, "times is empty")
        out = {k: data.get(k) for k in ("comp_id", "comp", "layer_id", "layer")}
        out["via"] = list(data.get("via") or [])          # precomp layers above it (D-37)
        out["times"] = times
        return out


class RemapsFlow(LayersFlow):
    """remaps.request {list, prints, focus, layers: [{comp_id, comp, layer_id, layer, print}]} from Maya (D-57):
    AE answers the Time Remap of each layer (`unchanged` when its print is still the same) and, with `list`, the
    layers of the comp open in AE that have one (their prints too with `prints`). Not recorded: it only reads,
    every few seconds while Maya follows AE."""
    DATA_TYPE = "ae_remaps"
    MAYA_KIND = "remaps.export.request"

    def payload(self, data: dict) -> dict:
        layers = data.get("layers") or []
        if not isinstance(layers, list) or not all(isinstance(x, dict) for x in layers):
            raise RequestFailed(protocol.E_BAD_MESSAGE, "layers must be a list of AE layers")
        return {"list": bool(data.get("list")), "prints": bool(data.get("prints")), "focus": bool(data.get("focus")),
                "layers": [{k: x.get(k) for k in ("comp_id", "comp", "layer_id", "layer", "print")} for x in layers]}


class PixelMapFlow(RelayToMaya):
    """pixelmap.request {info: SBCep.pixelMapInfo(), options} (D-24).

    The hub checks the AE data; Maya finds (or makes) the virtual layer for the AE layer, solves the
    camera values with core.pixel_mapping and applies them (one undo)."""
    DATA_TYPE = "pixel_mapping"
    MAYA_KIND = "pixelmap.apply.request"

    def payload(self, data: dict) -> dict:
        info = data["info"]
        try:
            comp, layer = info["comp"], info["layer"]
            for key in ("width", "height"):
                int(comp[key])
            for key in ("position", "anchorPoint"):
                [float(v) for v in layer[key][:2]]
            [float(v) for v in (layer["source_width"], layer["source_height"])]
        except (KeyError, TypeError, ValueError) as exc:
            raise RequestFailed(protocol.E_BAD_MESSAGE, "info: %s" % exc)
        options = data.get("options") or {}
        if not isinstance(options, dict):
            raise RequestFailed(protocol.E_BAD_MESSAGE, "options must be an object")
        return {"info": info, "options": options}
